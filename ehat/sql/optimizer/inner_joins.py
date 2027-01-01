from __future__ import annotations

import logging
from typing import FrozenSet, List, Optional

from ehat_semantics.sql.sql_exprs import SqlExpressionNode
from ehat_semantics.sql.sql_join_type import SqlJoinType
from typing_extensions import override

from ehat.sql.condition_columns import find_columns_with_value
from ehat.sql.optimizer.sql_query_plan_optimizer import SqlPlanOptimizer
from ehat.sql.sql_ctas_node import SqlCreateTableAsNode
from ehat.sql.sql_cte_node import SqlCteNode
from ehat.sql.sql_plan import SqlPlanNode, SqlPlanNodeVisitor
from ehat.sql.sql_select_node import SqlJoinDescription, SqlSelectStatementNode
from ehat.sql.sql_select_text_node import SqlSelectTextNode
from ehat.sql.sql_table_node import SqlTableNode

logger = logging.getLogger(__name__)


def _find_tables_with_match(condition: Optional[SqlExpressionNode]) -> FrozenSet[str]:
    """Return the tables that need a matching row, because all columns are NULL without one."""
    if condition is None:
        return frozenset()
    return frozenset(column.table_alias for column in find_columns_with_value(condition) if column.table_alias)


class SqlInnerJoinVisitor(SqlPlanNodeVisitor[SqlPlanNode]):
    """See `SqlInnerJoinOptimizer`."""

    @override
    def visit_cte_node(self, node: SqlCteNode) -> SqlPlanNode:
        return node.with_new_select(node.select_statement.accept(self))

    @override
    def visit_select_statement_node(self, node: SqlSelectStatementNode) -> SqlPlanNode:
        left_join_count = sum(join_desc.join_type is SqlJoinType.LEFT_OUTER for join_desc in node.join_descs)
        tables_with_match = _find_tables_with_match(node.where) if left_join_count else frozenset()
        join_descs: List[SqlJoinDescription] = []
        # The condition of an inner join can need the row of an earlier join, so this starts with the last one.
        for join_desc in reversed(node.join_descs):
            join_type = join_desc.join_type
            if join_type is SqlJoinType.LEFT_OUTER:
                left_join_count -= 1
                if join_desc.right_source_alias in tables_with_match:
                    join_type = SqlJoinType.INNER
            if join_type is SqlJoinType.INNER and left_join_count:
                tables_with_match |= _find_tables_with_match(join_desc.on_condition)
            join_descs.append(
                SqlJoinDescription(
                    right_source=join_desc.right_source.accept(self),
                    right_source_alias=join_desc.right_source_alias,
                    join_type=join_type,
                    on_condition=join_desc.on_condition,
                )
            )

        return SqlSelectStatementNode.create(
            description=node.description,
            select_columns=node.select_columns,
            from_source=node.from_source.accept(self),
            from_source_alias=node.from_source_alias,
            cte_sources=tuple(
                cte_source.with_new_select(cte_source.select_statement.accept(self)) for cte_source in node.cte_sources
            ),
            join_descs=tuple(reversed(join_descs)),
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


class SqlInnerJoinOptimizer(SqlPlanOptimizer):
    """Write `INNER JOIN` instead of `LEFT OUTER JOIN` if the query removes the rows without a match anyway.

    e.g. `trips LEFT OUTER JOIN stations ON ... WHERE stations.neighborhood = 'n1'`. Without a station, the neighborhood
    is NULL, so the condition isn't true.
    """

    @override
    def optimize(self, node: SqlPlanNode) -> SqlPlanNode:
        return node.accept(SqlInnerJoinVisitor())
