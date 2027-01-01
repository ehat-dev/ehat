from __future__ import annotations

import logging
from collections.abc import Mapping

from ehat_semantics.sql.sql_exprs import (
    SqlColumnReference,
    SqlColumnReferenceExpression,
    SqlComparison,
    SqlComparisonExpression,
    SqlExpressionNode,
    SqlLogicalExpression,
    SqlLogicalOperator,
)
from ehat_semantics.sql.sql_join_type import SqlJoinType
from typing_extensions import override

from ehat.sql.optimizer.sql_query_plan_optimizer import SqlPlanOptimizer
from ehat.sql.sql_ctas_node import SqlCreateTableAsNode
from ehat.sql.sql_cte_node import SqlCteNode
from ehat.sql.sql_expression_builders import make_coalesced_expr
from ehat.sql.sql_plan import SqlPlanNode, SqlPlanNodeVisitor, SqlSelectColumn
from ehat.sql.sql_select_node import SqlJoinDescription, SqlOrderByDescription, SqlSelectStatementNode
from ehat.sql.sql_select_text_node import SqlSelectTextNode
from ehat.sql.sql_table_node import SqlTableNode

logger = logging.getLogger(__name__)


def _find_join_keys(node: SqlSelectStatementNode) -> Mapping[str, SqlExpressionNode]:
    """Return the value of each join key by name, e.g. `{"day": COALESCE(a.day, b.day)}`.

    The result is empty unless all sources are combined with a FULL OUTER JOIN on columns that have the same names.
    """
    if not node.join_descs or node.join_descs[0].on_condition is None:
        return {}
    key_names = tuple(
        dict.fromkeys(ref.col_ref.column_name for ref in node.join_descs[0].on_condition.lineage.column_reference_exprs)
    )
    table_aliases = [node.from_source_alias]
    for join in node.join_descs:
        if join.join_type is not SqlJoinType.FULL_OUTER or join.on_condition is None or not key_names:
            return {}
        equalities = tuple(
            SqlComparisonExpression.create(
                make_coalesced_expr(table_aliases, key_name),
                SqlComparison.EQUALS,
                SqlColumnReferenceExpression.from_column_reference(join.right_source_alias, key_name),
            )
            for key_name in key_names
        )
        expected_condition = (
            SqlLogicalExpression.create(SqlLogicalOperator.AND, equalities) if len(equalities) > 1 else equalities[0]
        )
        if not join.on_condition.matches(expected_condition):
            return {}
        table_aliases.append(join.right_source_alias)
    return {key_name: make_coalesced_expr(table_aliases, key_name) for key_name in key_names}


def _merge_join_keys(node: SqlSelectStatementNode) -> SqlSelectStatementNode:
    """Return the query with USING, or the same node if USING isn't possible."""
    join_keys = _find_join_keys(node)
    if not join_keys or node.where:
        return node

    def replace(expr: SqlExpressionNode) -> SqlExpressionNode:
        for key_name, key_expr in join_keys.items():
            if expr.matches(key_expr):
                return SqlColumnReferenceExpression.create(
                    SqlColumnReference(node.from_source_alias, key_name), should_render_table_alias=False
                )
        return expr

    select_columns = tuple(SqlSelectColumn(replace(x.expr), x.column_alias) for x in node.select_columns)
    group_bys = tuple(SqlSelectColumn(replace(x.expr), x.column_alias) for x in node.group_bys)
    order_bys = tuple(SqlOrderByDescription(replace(x.expr), x.desc) for x in node.order_bys)

    exprs = (*(x.expr for x in select_columns), *(x.expr for x in group_bys), *(x.expr for x in order_bys))
    # PostgreSQL doesn't see `DATE_TRUNC('month', COALESCE(a.day, b.day))` as a function of the grouped `day`.
    is_key_used_in_other_way = any(
        expr.lineage.contains_string_exprs
        or any(
            ref.should_render_table_alias and ref.col_ref.column_name in join_keys
            for ref in expr.lineage.column_reference_exprs
        )
        for expr in exprs
    )
    # `ORDER BY day` sorts by the output column `day`, e.g. in `SELECT day AS my_day, MAX(a.trips) AS day`.
    has_other_column_with_key_name = any(
        column.column_alias.lower() == key_name.lower() and not column.expr.matches(key_expr)
        for column in node.select_columns
        for key_name, key_expr in join_keys.items()
    )
    if is_key_used_in_other_way or has_other_column_with_key_name:
        return node

    return SqlSelectStatementNode.create(
        description=node.description,
        select_columns=select_columns,
        from_source=node.from_source,
        from_source_alias=node.from_source_alias,
        cte_sources=node.cte_sources,
        join_descs=tuple(
            SqlJoinDescription(
                right_source=join.right_source,
                right_source_alias=join.right_source_alias,
                join_type=join.join_type,
                using_column_names=tuple(join_keys),
            )
            for join in node.join_descs
        ),
        group_bys=group_bys,
        order_bys=order_bys,
        limit=node.limit,
        distinct=node.distinct,
    )


class _JoinKeyMergerVisitor(SqlPlanNodeVisitor[SqlPlanNode]):
    @override
    def visit_cte_node(self, node: SqlCteNode) -> SqlPlanNode:
        return node.with_new_select(node.select_statement.accept(self))

    @override
    def visit_select_statement_node(self, node: SqlSelectStatementNode) -> SqlPlanNode:
        node = _merge_join_keys(node)
        return SqlSelectStatementNode.create(
            description=node.description,
            select_columns=node.select_columns,
            from_source=node.from_source.accept(self),
            from_source_alias=node.from_source_alias,
            cte_sources=tuple(cte.with_new_select(cte.select_statement.accept(self)) for cte in node.cte_sources),
            join_descs=tuple(join.with_right_source(join.right_source.accept(self)) for join in node.join_descs),
            group_bys=node.group_bys,
            order_bys=node.order_bys,
            where=node.where,
            limit=node.limit,
            distinct=node.distinct,
        )

    @override
    def visit_table_node(self, node: SqlTableNode) -> SqlPlanNode:
        return node

    @override
    def visit_query_from_clause_node(self, node: SqlSelectTextNode) -> SqlPlanNode:
        return node

    @override
    def visit_create_table_as_node(self, node: SqlCreateTableAsNode) -> SqlPlanNode:
        return SqlCreateTableAsNode.create(sql_table=node.sql_table, parent_node=node.parent_node.accept(self))


class SqlJoinKeyMerger(SqlPlanOptimizer):
    """Joins with USING when sources are combined on columns with the same names.

    e.g. from

    SELECT COALESCE(a.day, b.day) AS day, MAX(a.trips) AS trips, MAX(b.fares) AS fares
    FROM a
    FULL OUTER JOIN b ON a.day = b.day
    GROUP BY COALESCE(a.day, b.day)

    to

    SELECT day, MAX(a.trips) AS trips, MAX(b.fares) AS fares
    FROM a
    FULL OUTER JOIN b USING (day)
    GROUP BY day

    The name of a key without a table has the value from the side that has the row. Only use this for databases where
    that is known to be so.

    Run this last, because the other optimizers don't know about `using_column_names`.
    """

    @override
    def optimize(self, node: SqlPlanNode) -> SqlPlanNode:
        return node.accept(_JoinKeyMergerVisitor())
