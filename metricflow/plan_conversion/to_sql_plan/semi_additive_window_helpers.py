from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from typing import Dict, FrozenSet, List, Optional, Sequence, Set

import sqlglot
from metricflow_semantics.sql.sql_exprs import SqlExpressionNode
from sqlglot.errors import SqlglotError
from sqlglot.tokens import TokenType
from typing_extensions import override

from metricflow.dataflow.dataflow_plan import DataflowPlanNode
from metricflow.dataflow.dataflow_plan_visitor import DataflowPlanNodeVisitorWithDefaultHandler
from metricflow.dataflow.nodes.join_over_time import JoinOverTimeRangeNode
from metricflow.dataflow.nodes.join_to_custom_granularity import JoinToCustomGranularityNode
from metricflow.dataflow.nodes.join_to_time_spine import JoinToTimeSpineNode
from metricflow.dataflow.nodes.metric_time_transform import MetricTimeDimensionTransformNode
from metricflow.dataflow.nodes.order_by_limit import OrderByLimitNode
from metricflow.dataflow.nodes.semi_additive_join import SemiAdditiveJoinNode
from metricflow.dataset.sql_dataset import SqlDataSet
from metricflow.protocols.sql_client import SqlEngine
from metricflow.sql.sql_ctas_node import SqlCreateTableAsNode
from metricflow.sql.sql_cte_node import SqlCteNode
from metricflow.sql.sql_plan import SqlPlanNode, SqlPlanNodeVisitor
from metricflow.sql.sql_select_node import SqlSelectStatementNode
from metricflow.sql.sql_select_text_node import SqlSelectTextNode
from metricflow.sql.sql_table_node import SqlTableNode
from metricflow_semantic_interfaces.naming.keywords import METRIC_TIME_ELEMENT_NAME
from metricflow_semantic_interfaces.type_enums import TimeGranularity

logger = logging.getLogger(__name__)

# Short internal alias for the synthetic `MIN|MAX(ds) OVER (...)` column so PostgreSQL's 63-byte
# identifier truncation can never collapse it onto a long source time-dimension column name.
_INTERNAL_WINDOW_COLUMN_PREFIX = "__mf_sa_win"
_POSTGRES_MAX_IDENTIFIER_BYTES = 63

# Pure deterministic core SQL operator AST node keys permitted in `SqlStringExpression`s inside a
# semi-additive parent SQL plan. Portable across all `sqlglot>=20.0.0` releases.
_SAFE_DETERMINISTIC_SQL_AST_KEYS: FrozenSet[str] = frozenset(
    (
        "and",
        "or",
        "not",
        "paren",
        "eq",
        "neq",
        "gt",
        "gte",
        "lt",
        "lte",
        "is",
        "in",
        "between",
        "like",
        "ilike",
        "nullsafeeq",
        "literal",
        "boolean",
        "null",
        "neg",
        "column",
        "identifier",
        "placeholder",
        "parameter",
        "cast",
        "trycast",
        "datatype",
        "datatypeparam",
        "interval",
        "var",
        "tuple",
        "add",
        "sub",
        "mul",
        "div",
        "case",
        "if",
    )
)

# Matches static ISO-8601 date, timestamp, or time literals permitted inside temporal CAST/TRY_CAST expressions,
# rejecting relative clock literals such as 'now' or 'today'. Examples: '2020-01-01', '2020-01-01 00:00:00', '12:30:00'.
_ISO_TEMPORAL_LITERAL_RE = re.compile(
    r"^(?:\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?|\d{2}:\d{2}:\d{2}(?:\.\d+)?)$"
)

_VALUE_PREDECESSOR_TOKEN_TYPES: FrozenSet[TokenType] = frozenset(
    (
        TokenType.VAR,
        TokenType.IDENTIFIER,
        TokenType.STRING,
        TokenType.NUMBER,
        TokenType.R_PAREN,
        TokenType.NULL,
        TokenType.TRUE,
        TokenType.FALSE,
    )
)


def is_deterministic_sql_expr(sql_text: str) -> bool:
    """Return True iff `sql_text` uses only pure deterministic core SQL operators and unqualified columns.

    Rejects named functions/macros (`nextval(...)`, `random()`, `mod(...)`, `"ident"(...)`), qualified references
    (e.g. `seq.NEXTVAL`), bare `Var` outside `INTERVAL`/`DataType`/`Placeholder`/`Parameter`, standalone `IF(...)`,
    and non-ISO temporal casts (e.g. `CAST(('now') AS TIMESTAMP)`).
    """
    try:
        tokens = sqlglot.Tokenizer().tokenize(sql_text)
        parsed = sqlglot.parse_one(sql_text)

        for idx in range(len(tokens) - 1):
            tok = tokens[idx]
            if tokens[idx + 1].token_type != TokenType.L_PAREN:
                continue
            if tok.token_type == TokenType.IDENTIFIER:
                return False
            upper_text = tok.text.upper()
            if tok.token_type == TokenType.VAR and upper_text not in ("CAST", "TRY_CAST"):
                return False
            if upper_text in ("LIKE", "ILIKE"):
                if idx == 0 or tokens[idx - 1].token_type not in _VALUE_PREDECESSOR_TOKEN_TYPES:
                    return False

        for ast_node in parsed.find_all(sqlglot.exp.Expression):
            if ast_node.key not in _SAFE_DETERMINISTIC_SQL_AST_KEYS:
                return False
            if ast_node.key == "if" and (ast_node.parent is None or ast_node.parent.key != "case"):
                return False
            if ast_node.key == "column" and ast_node.args.get("table"):
                return False
            if ast_node.key == "var":
                parent = ast_node.parent
                allowed_var = parent is not None and (
                    (parent.key == "interval" and ast_node is parent.args.get("unit"))
                    or parent.key == "datatype"
                    or (parent.key in ("placeholder", "parameter") and ast_node is parent.args.get("this"))
                )
                if not allowed_var:
                    return False
            if ast_node.key in ("cast", "trycast"):
                to_expr = ast_node.args.get("to")
                if to_expr is None:
                    return False
                to_sql = to_expr.sql().lower()
                if "date" in to_sql or "time" in to_sql:
                    inner_expr = ast_node.this
                    while inner_expr is not None and inner_expr.key == "paren":
                        inner_expr = inner_expr.this
                    if inner_expr is None:
                        return False
                    if inner_expr.key == "null":
                        continue
                    if inner_expr.key != "literal":
                        return False
                    if (
                        inner_expr.is_string
                        and _ISO_TEMPORAL_LITERAL_RE.fullmatch(str(inner_expr.this).strip()) is None
                    ):
                        return False
    except (SqlglotError, RecursionError):
        return False

    return True


class _AncestorInspectionResult:
    """Mutable accumulator for a single O(V + E) scan of `SemiAdditiveJoinNode` dataflow ancestors."""

    def __init__(self) -> None:
        self.has_order_by_limit = False
        self.has_time_spine_or_range_or_custom_join = False
        self.metric_time_agg_dim_names: Set[str] = set()


class _AncestorInspectorVisitor(DataflowPlanNodeVisitorWithDefaultHandler[None]):
    def __init__(self, result: _AncestorInspectionResult) -> None:
        self._result = result

    @override
    def _default_handler(self, node: DataflowPlanNode) -> None:
        return

    @override
    def visit_order_by_limit_node(self, node: OrderByLimitNode) -> None:
        self._result.has_order_by_limit = True

    @override
    def visit_join_to_time_spine_node(self, node: JoinToTimeSpineNode) -> None:
        self._result.has_time_spine_or_range_or_custom_join = True

    @override
    def visit_join_over_time_range_node(self, node: JoinOverTimeRangeNode) -> None:
        self._result.has_time_spine_or_range_or_custom_join = True

    @override
    def visit_join_to_custom_granularity_node(self, node: JoinToCustomGranularityNode) -> None:
        self._result.has_time_spine_or_range_or_custom_join = True

    @override
    def visit_metric_time_dimension_transform_node(self, node: MetricTimeDimensionTransformNode) -> None:
        self._result.metric_time_agg_dim_names.add(node.aggregation_time_dimension_reference.element_name)


class _SqlPlanIsDeterministicVisitor(SqlPlanNodeVisitor[bool]):
    """Verifies every SQL expression in a `SemiAdditiveJoinNode`'s parent SQL plan (including CTEs) is deterministic."""

    def __init__(self, cte_alias_to_select: Optional[Mapping[str, SqlPlanNode]] = None) -> None:
        self._cte_alias_to_select: Mapping[str, SqlPlanNode] = cte_alias_to_select or {}
        self._memo: Dict[SqlPlanNode, bool] = {}
        self._visiting: Set[SqlPlanNode] = set()

    def _visit_select(self, node: SqlSelectStatementNode) -> bool:
        if node.limit is not None:
            return False

        exprs: List[SqlExpressionNode] = [col.expr for col in node.select_columns]
        exprs.extend(gb.expr for gb in node.group_bys)
        exprs.extend(ob.expr for ob in node.order_bys)
        if node.where is not None:
            exprs.append(node.where)
        for jd in node.join_descs:
            if jd.on_condition is not None:
                exprs.append(jd.on_condition)

        for expr in exprs:
            if not expr.is_deterministic:
                return False
            for str_expr in expr.lineage.string_exprs:
                if not is_deterministic_sql_expr(str_expr.sql_expr):
                    return False

        return all(parent.accept(self) for parent in node.parent_nodes)

    @override
    def visit_select_statement_node(self, node: SqlSelectStatementNode) -> bool:
        cached = self._memo.get(node)
        if cached is not None:
            return cached
        result = self._visit_select(node)
        self._memo[node] = result
        return result

    @override
    def visit_table_node(self, node: SqlTableNode) -> bool:
        if node.sql_table.schema_name is None:
            cte_select = self._cte_alias_to_select.get(node.sql_table.table_name)
            if cte_select is not None:
                if cte_select in self._visiting:
                    return False
                cached = self._memo.get(cte_select)
                if cached is not None:
                    return cached
                self._visiting.add(cte_select)
                try:
                    result = cte_select.accept(self)
                finally:
                    self._visiting.remove(cte_select)
                self._memo[cte_select] = result
                return result
        return True

    @override
    def visit_query_from_clause_node(self, node: SqlSelectTextNode) -> bool:
        return False

    @override
    def visit_create_table_as_node(self, node: SqlCreateTableAsNode) -> bool:
        return node.parent_node.accept(self)

    @override
    def visit_cte_node(self, node: SqlCteNode) -> bool:
        cached = self._memo.get(node)
        if cached is not None:
            return cached
        result = node.select_statement.accept(self)
        self._memo[node] = result
        return result


def can_use_window_function_for_semi_additive(
    node: SemiAdditiveJoinNode,
    from_data_set: SqlDataSet,
    sql_engine_type: Optional[SqlEngine] = None,
    cte_alias_to_select: Optional[Mapping[str, SqlPlanNode]] = None,
) -> bool:
    """Return True iff `node` satisfies all semantic-equivalence preconditions for single-pass window rendering.

    Preconditions verified:
      1. Dialect partition-key compatibility: BigQuery allows `FLOAT64` in `GROUP BY` / `INNER JOIN` but explicitly
         prohibits `FLOAT64` in window `PARTITION BY`. Since MetricFlow semantic models do not carry physical
         warehouse column types for entities, BigQuery retains the self-join whenever `entity_references` is
         non-empty (while still optimizing global `OVER ()` and time-dimension-only `OVER (PARTITION BY ...)`).
      2. Parent SQL plan (including any referenced generated CTE definitions) and dataflow ancestors are deterministic
         (no `LIMIT`, `SqlSelectTextNode`, non-deterministic AST expressions, or volatile/macro
         `SqlStringExpression`s such as `nextval(...)`).
      3. When `queried_time_dimension_spec` is present, `time_dimension_spec` strictly functionally determines it:
         - Local time dimensions (`len(entity_links) == 0`), standard granularity (`not has_custom_grain`),
           and no `date_part` (which has `base_granularity=None`).
         - Coarser or equal base granularity (`queried_grain >= time_dim_grain`), excluding `WEEK` -> `MONTH`/
           `QUARTER`/`YEAR` because Monday-start weeks straddle month/quarter/year boundaries.
         - No `JoinToTimeSpineNode`, `JoinOverTimeRangeNode`, or `JoinToCustomGranularityNode` ancestor that can
           decouple `metric_time` from the source `time_dimension_spec`.
         - `queried_spec.element_name` matches `node.time_dimension_spec.element_name`, or equals `metric_time`
           backed exclusively by a `MetricTimeDimensionTransformNode` for `node.time_dimension_spec.element_name`.
    """
    if sql_engine_type is SqlEngine.BIGQUERY and len(node.entity_references) > 0:
        return False

    queried_spec = node.queried_time_dimension_spec
    if queried_spec is not None:
        if len(queried_spec.entity_links) > 0 or len(node.time_dimension_spec.entity_links) > 0:
            return False
        if (
            queried_spec.has_custom_grain
            or node.time_dimension_spec.has_custom_grain
            or queried_spec.date_part is not None
        ):
            return False
        queried_grain = queried_spec.base_granularity
        time_dim_grain = node.time_dimension_spec.base_granularity
        if queried_grain is None or time_dim_grain is None:
            return False
        if queried_grain < time_dim_grain:
            return False
        # Monday-start weeks straddle month/quarter/year boundaries, so `ds__week` does not determine them.
        if time_dim_grain is TimeGranularity.WEEK and queried_grain > TimeGranularity.WEEK:
            return False
        if queried_spec.element_name not in (node.time_dimension_spec.element_name, METRIC_TIME_ELEMENT_NAME):
            return False

    # Walk all unique dataflow ancestors in O(V + E).
    inspection = _AncestorInspectionResult()
    inspector = _AncestorInspectorVisitor(inspection)
    seen: Set[DataflowPlanNode] = set()
    stack: List[DataflowPlanNode] = [node.parent_node]
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        current.accept(inspector)
        stack.extend(current.parent_nodes)

    if inspection.has_order_by_limit:
        return False

    if queried_spec is not None:
        if inspection.has_time_spine_or_range_or_custom_join:
            return False
        if queried_spec.element_name == METRIC_TIME_ELEMENT_NAME:
            if inspection.metric_time_agg_dim_names != {node.time_dimension_spec.element_name}:
                return False

    return from_data_set.checked_sql_select_node.accept(
        _SqlPlanIsDeterministicVisitor(cte_alias_to_select=cte_alias_to_select)
    )


def select_safe_window_column_alias(existing_col_aliases: Sequence[str]) -> str:
    """Return a short, collision-free internal window alias safe under PostgreSQL's 63-byte identifier truncation."""
    blocked_full = {alias.lower() for alias in existing_col_aliases}
    blocked_pg_prefixes = {
        alias.lower().encode("utf-8")[:_POSTGRES_MAX_IDENTIFIER_BYTES] for alias in existing_col_aliases
    }

    candidate = _INTERNAL_WINDOW_COLUMN_PREFIX
    suffix_idx = 0
    while (
        candidate.lower() in blocked_full
        or candidate.lower().encode("utf-8")[:_POSTGRES_MAX_IDENTIFIER_BYTES] in blocked_pg_prefixes
    ):
        candidate = f"{_INTERNAL_WINDOW_COLUMN_PREFIX}_{suffix_idx}"
        suffix_idx += 1
    return candidate
