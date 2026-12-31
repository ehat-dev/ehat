"""Checks that a SQL expression can be evaluated on rows that a filter used to exclude."""

from __future__ import annotations

import logging
import re
from typing import Dict, FrozenSet, Optional, Set

import sqlglot
from sqlglot.errors import SqlglotError
from sqlglot.tokens import TokenType
from typing_extensions import override

from metricflow.dataset.sql_dataset import SqlDataSet
from metricflow.sql.optimizer.column_pruning.column_pruner import SqlColumnPrunerOptimizer
from metricflow.sql.sql_ctas_node import SqlCreateTableAsNode
from metricflow.sql.sql_cte_node import SqlCteNode
from metricflow.sql.sql_plan import SqlPlanNode, SqlPlanNodeVisitor
from metricflow.sql.sql_select_node import SqlSelectStatementNode
from metricflow.sql.sql_select_text_node import SqlSelectTextNode
from metricflow.sql.sql_table_node import SqlTableNode

logger = logging.getLogger(__name__)

# Pure deterministic core SQL operator AST keys permitted in filters rewritten into `CASE WHEN` and `WHERE ... OR ...`,
# and in projected semantic-model expressions evaluated across merged branches. Excludes named functions/macros,
# `mod`, `div`, and non-literal `CAST`/`TRY_CAST` so expressions cannot produce volatile values or fail on rows
# previously filtered out by another branch. Key-based matching works across all `sqlglot>=20.0.0` releases.
_SAFE_CONDITIONAL_SQL_AST_KEYS: FrozenSet[str] = frozenset(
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
        "case",
        "if",
    )
)

_ARITHMETIC_AST_KEYS: FrozenSet[str] = frozenset(("add", "sub", "mul"))

# Matches static ISO-8601 date, timestamp, or time literals permitted inside temporal CAST/TRY_CAST expressions,
# rejecting relative clock literals such as 'now' or 'today'. Examples: '2020-01-01', '2020-01-01T12:30:00Z', '08:15:00'.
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


def extract_safe_sql_columns(
    sql_text: str,
    *,
    allow_arithmetic: bool = True,
    allow_newlines: bool = False,
) -> Optional[FrozenSet[str]]:
    """Return lowercased column names referenced in `sql_text` if pure, deterministic, and error-safe, else `None`.

    Rejects:
      - Newlines when `allow_newlines=False` (prevents `CASE WHEN` indentation from altering multiline string literals).
      - Comment-bearing SQL (prevents trailing `--` comments from breaking single-line `(...) OR (...)` rendering).
      - Unparseable SQL or AST nodes outside `_SAFE_CONDITIONAL_SQL_AST_KEYS` (functions, macros, `mod`, `div`).
      - Named function-call syntax (`ident(...)`, `"ident"(...)`, call-form `LIKE(...)`) except `CAST`/`TRY_CAST`.
      - Qualified column references (e.g. `seq.NEXTVAL` or table-qualified names).
      - Bare `Var` nodes outside `INTERVAL` units, `DataType` specs, or `Placeholder`/`Parameter` names.
      - Standalone `IF(...)` outside `CASE WHEN ... THEN ... END`.
      - Non-literal `CAST`/`TRY_CAST` (prevents cross-branch type-cast errors) and non-ISO temporal literal casts.
    """
    if not allow_newlines and ("\n" in sql_text or "\r" in sql_text):
        return None

    try:
        tokens = sqlglot.Tokenizer().tokenize(sql_text)
        parsed = sqlglot.parse_one(sql_text)
    except SqlglotError:
        return None

    if any(tok.comments for tok in tokens):
        return None

    for idx in range(len(tokens) - 1):
        tok = tokens[idx]
        if tokens[idx + 1].token_type != TokenType.L_PAREN:
            continue
        if tok.token_type == TokenType.IDENTIFIER:
            return None
        upper_text = tok.text.upper()
        if tok.token_type == TokenType.VAR and upper_text not in ("CAST", "TRY_CAST"):
            return None
        if upper_text in ("LIKE", "ILIKE"):
            if idx == 0 or tokens[idx - 1].token_type not in _VALUE_PREDECESSOR_TOKEN_TYPES:
                return None

    referenced_columns: Set[str] = set()
    for ast_node in parsed.find_all(sqlglot.exp.Expression):
        if ast_node.key not in _SAFE_CONDITIONAL_SQL_AST_KEYS:
            return None
        if not allow_arithmetic:
            if ast_node.key in _ARITHMETIC_AST_KEYS:
                return None
            # Non-literal unary negation can overflow on minimum signed integers.
            if ast_node.key == "neg" and (ast_node.this is None or ast_node.this.key != "literal"):
                return None
        if ast_node.key == "if" and (ast_node.parent is None or ast_node.parent.key != "case"):
            return None
        if ast_node.key == "column":
            if ast_node.args.get("table"):
                return None
            col_name = ast_node.name
            if not col_name:
                return None
            referenced_columns.add(col_name.lower())
        if ast_node.key == "var":
            parent = ast_node.parent
            allowed_var = parent is not None and (
                (parent.key == "interval" and ast_node is parent.args.get("unit"))
                or parent.key == "datatype"
                or (parent.key in ("placeholder", "parameter") and ast_node is parent.args.get("this"))
            )
            if not allowed_var:
                return None
        if ast_node.key in ("cast", "trycast"):
            to_expr = ast_node.args.get("to")
            if to_expr is None:
                return None
            inner_expr = ast_node.this
            while inner_expr is not None and inner_expr.key == "paren":
                inner_expr = inner_expr.this
            if inner_expr is None:
                return None
            if inner_expr.key == "null":
                continue
            # Require static literal operand so evaluating casts across merged rows cannot raise cast errors.
            if inner_expr.key != "literal":
                return None
            to_sql = to_expr.sql().lower()
            if ("date" in to_sql or "time" in to_sql) and inner_expr.is_string:
                if _ISO_TEMPORAL_LITERAL_RE.fullmatch(str(inner_expr.this).strip()) is None:
                    return None

    return frozenset(referenced_columns)


class _SqlPlanExpressionsAreSafeVisitor(SqlPlanNodeVisitor[bool]):
    """Verifies every retained SQL expression in a pruned base SQL plan is deterministic and error-safe."""

    def __init__(self) -> None:
        self._memo: Dict[SqlPlanNode, bool] = {}

    def _visit_select(self, node: SqlSelectStatementNode) -> bool:
        if node.limit is not None:
            return False

        exprs = [col.expr for col in node.select_columns]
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
                # Forbid newlines (prevents indentation from altering multiline string literals) and
                # potentially overflowing arithmetic (prevents overflow on rows excluded by a branch filter).
                if extract_safe_sql_columns(str_expr.sql_expr, allow_arithmetic=False, allow_newlines=False) is None:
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
        return True

    @override
    def visit_query_from_clause_node(self, node: SqlSelectTextNode) -> bool:
        # Arbitrary raw SQL text cannot be proven deterministic or error-safe across merged branches.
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


def source_expressions_are_safe(projected_dataset: SqlDataSet) -> bool:
    """Prune `projected_dataset` and verify all retained source expressions are deterministic and error-safe."""
    pruned_sql = SqlColumnPrunerOptimizer().optimize(projected_dataset.checked_sql_select_node)
    return pruned_sql.accept(_SqlPlanExpressionsAreSafeVisitor())
