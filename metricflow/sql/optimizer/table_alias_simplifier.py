from __future__ import annotations

import logging
from typing import Optional

from metricflow_semantics.sql.sql_exprs import SqlExpressionNode
from typing_extensions import override

from metricflow.sql.optimizer.sql_query_plan_optimizer import SqlPlanOptimizer
from metricflow.sql.sql_ctas_node import SqlCreateTableAsNode
from metricflow.sql.sql_cte_node import SqlCteNode
from metricflow.sql.sql_plan import (
    SqlPlanNode,
    SqlPlanNodeVisitor,
    SqlSelectColumn,
)
from metricflow.sql.sql_select_node import SqlOrderByDescription, SqlSelectStatementNode
from metricflow.sql.sql_select_text_node import SqlSelectTextNode
from metricflow.sql.sql_table_node import SqlTableNode

logger = logging.getLogger(__name__)


class SqlTableAliasSimplifierVisitor(SqlPlanNodeVisitor[SqlPlanNode]):
    """Visits the SQL query plan to see if table aliases can be omitted when rendering column references."""

    def __init__(self, has_ambiguous_alias_resolution: bool) -> None:  # noqa: D107
        self._has_ambiguous_alias_resolution = has_ambiguous_alias_resolution

    @override
    def visit_cte_node(self, node: SqlCteNode) -> SqlPlanNode:
        return node.with_new_select(node.select_statement.accept(self))

    def visit_select_statement_node(self, node: SqlSelectStatementNode) -> SqlPlanNode:  # noqa: D102
        # ClickHouse can substitute SELECT aliases throughout the statement, even with a single
        # source. A pass-through like src.amount AS amount does not change what amount means.
        shadowing_aliases = set()
        if self._has_ambiguous_alias_resolution and not node.join_descs:
            for column in node.select_columns:
                reference = column.expr.as_column_reference_expression
                if reference is None or reference.col_ref.column_name != column.column_alias:
                    shadowing_aliases.add(column.column_alias)

        def simplify(expr: SqlExpressionNode, defining_alias: Optional[str] = None) -> SqlExpressionNode:
            if node.join_descs:
                return expr
            # ClickHouse does not substitute an alias within its own definition (e.g. SUM(x) AS x).
            # Explicit output aliases and raw SQL are separate from these source references.
            needs_qualification = bool(shadowing_aliases) and any(
                ref.col_ref.column_name != defining_alias and ref.col_ref.column_name in shadowing_aliases
                for ref in expr.lineage.column_reference_exprs
            )
            return expr.rewrite(should_render_table_alias=needs_qualification)

        return SqlSelectStatementNode.create(
            description=node.description,
            select_columns=tuple(
                SqlSelectColumn(expr=simplify(x.expr, defining_alias=x.column_alias), column_alias=x.column_alias)
                for x in node.select_columns
            ),
            from_source=node.from_source.accept(self),
            from_source_alias=node.from_source_alias,
            cte_sources=tuple(
                cte_source.with_new_select(cte_source.select_statement.accept(self)) for cte_source in node.cte_sources
            ),
            join_descs=tuple(x.with_right_source(x.right_source.accept(self)) for x in node.join_descs),
            group_bys=tuple(
                SqlSelectColumn(expr=simplify(x.expr), column_alias=x.column_alias) for x in node.group_bys
            ),
            order_bys=tuple(SqlOrderByDescription(expr=simplify(x.expr), desc=x.desc) for x in node.order_bys),
            where=simplify(node.where) if node.where else None,
            limit=node.limit,
            distinct=node.distinct,
        )

    def visit_table_node(self, node: SqlTableNode) -> SqlPlanNode:  # noqa: D102
        return node

    def visit_query_from_clause_node(self, node: SqlSelectTextNode) -> SqlPlanNode:  # noqa: D102
        return node

    def visit_create_table_as_node(self, node: SqlCreateTableAsNode) -> SqlPlanNode:  # noqa: D102
        return SqlCreateTableAsNode.create(
            sql_table=node.sql_table,
            parent_node=node.parent_node.accept(self),
        )


class SqlTableAliasSimplifier(SqlPlanOptimizer):
    """Simplify queries by eliminating table aliases when possible.

    e.g. from

    SELECT b.foo
    FROM (
      SELECT a.foo FROM bar a
    ) b

    to

    SELECT foo
    FROM (
      SELECT foo FROM bar a
    ) b
    """

    def __init__(self, has_ambiguous_alias_resolution: bool = False) -> None:  # noqa: D107
        self._has_ambiguous_alias_resolution = has_ambiguous_alias_resolution

    def optimize(self, node: SqlPlanNode) -> SqlPlanNode:  # noqa: D102
        return node.accept(SqlTableAliasSimplifierVisitor(self._has_ambiguous_alias_resolution))
