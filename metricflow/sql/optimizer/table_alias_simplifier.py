from __future__ import annotations

import logging

from typing_extensions import override

from metricflow.sql.optimizer.sql_query_plan_optimizer import SqlPlanOptimizer
from metricflow.sql.sql_ctas_node import SqlCreateTableAsNode
from metricflow.sql.sql_cte_node import SqlCteNode
from metricflow.sql.sql_plan import (
    SqlPlanNode,
    SqlPlanNodeVisitor,
    SqlSelectColumn,
)
from metricflow.sql.sql_select_node import SqlJoinDescription, SqlOrderByDescription, SqlSelectStatementNode
from metricflow.sql.sql_select_text_node import SqlSelectTextNode
from metricflow.sql.sql_table_node import SqlTableNode

logger = logging.getLogger(__name__)


class SqlTableAliasSimplifierVisitor(SqlPlanNodeVisitor[SqlPlanNode]):
    """Visits the SQL query plan to see if table aliases can be omitted when rendering column references."""

    def __init__(self, has_ambiguous_alias_resolution: bool = False) -> None:
        """Initializer.

        Args:
            has_ambiguous_alias_resolution: When True (e.g. ClickHouse), avoid stripping table aliases from `WHERE`
            when a column reference matches a non-identity `SELECT` column alias, preventing the engine from
            resolving the `WHERE` reference to an aggregate or computed `SELECT` alias.
        """
        self._has_ambiguous_alias_resolution = has_ambiguous_alias_resolution

    @staticmethod
    def _where_collides_with_non_identity_select_alias(node: SqlSelectStatementNode) -> bool:
        """Return True iff `node.where` references a column name shadowed by a non-identity `SELECT` alias."""
        if node.where is None:
            return False
        non_identity_aliases = set()
        for select_column in node.select_columns:
            col_ref_expr = select_column.expr.as_column_reference_expression
            if col_ref_expr is None or col_ref_expr.col_ref.column_name != select_column.column_alias:
                non_identity_aliases.add(select_column.column_alias)
        if not non_identity_aliases:
            return False
        return any(
            col_ref_expr.col_ref.column_name in non_identity_aliases
            for col_ref_expr in node.where.lineage.column_reference_exprs
        )

    @override
    def visit_cte_node(self, node: SqlCteNode) -> SqlPlanNode:
        return node.with_new_select(node.select_statement.accept(self))

    def visit_select_statement_node(self, node: SqlSelectStatementNode) -> SqlPlanNode:  # noqa: D102
        # If there is only a single source in the SELECT, no table aliases are required since there's no ambiguity.
        should_simplify_table_aliases = len(node.join_descs) == 0

        if should_simplify_table_aliases:
            keep_where_qualified = (
                self._has_ambiguous_alias_resolution and self._where_collides_with_non_identity_select_alias(node)
            )
            return SqlSelectStatementNode.create(
                description=node.description,
                select_columns=tuple(
                    SqlSelectColumn(expr=x.expr.rewrite(should_render_table_alias=False), column_alias=x.column_alias)
                    for x in node.select_columns
                ),
                from_source=node.from_source.accept(self),
                from_source_alias=node.from_source_alias,
                cte_sources=tuple(
                    cte_source.with_new_select(cte_source.select_statement.accept(self))
                    for cte_source in node.cte_sources
                ),
                group_bys=tuple(
                    SqlSelectColumn(expr=x.expr.rewrite(should_render_table_alias=False), column_alias=x.column_alias)
                    for x in node.group_bys
                ),
                order_bys=tuple(
                    SqlOrderByDescription(expr=x.expr.rewrite(should_render_table_alias=False), desc=x.desc)
                    for x in node.order_bys
                ),
                where=(
                    None
                    if node.where is None
                    else (node.where if keep_where_qualified else node.where.rewrite(should_render_table_alias=False))
                ),
                limit=node.limit,
                distinct=node.distinct,
            )

        return SqlSelectStatementNode.create(
            description=node.description,
            select_columns=node.select_columns,
            from_source=node.from_source.accept(self),
            from_source_alias=node.from_source_alias,
            cte_sources=tuple(
                cte_source.with_new_select(cte_source.select_statement.accept(self)) for cte_source in node.cte_sources
            ),
            join_descs=tuple(
                SqlJoinDescription(
                    right_source=x.right_source.accept(self),
                    right_source_alias=x.right_source_alias,
                    on_condition=x.on_condition,
                    join_type=x.join_type,
                )
                for x in node.join_descs
            ),
            group_bys=node.group_bys,
            order_bys=node.order_bys,
            where=node.where,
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
        return node.accept(
            SqlTableAliasSimplifierVisitor(has_ambiguous_alias_resolution=self._has_ambiguous_alias_resolution)
        )
