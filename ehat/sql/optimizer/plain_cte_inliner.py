from __future__ import annotations

import logging
from typing import Mapping

from typing_extensions import override

from ehat.sql.optimizer.sql_query_plan_optimizer import SqlPlanOptimizer
from ehat.sql.sql_ctas_node import SqlCreateTableAsNode
from ehat.sql.sql_cte_node import SqlCteNode
from ehat.sql.sql_plan import SqlPlanNode, SqlPlanNodeVisitor
from ehat.sql.sql_select_node import SqlSelectStatementNode
from ehat.sql.sql_select_text_node import SqlSelectTextNode
from ehat.sql.sql_table_node import SqlTableNode

logger = logging.getLogger(__name__)


def _returns_rows_of_table(node: SqlPlanNode) -> bool:
    """Whether the query returns a row for each row of a table, with the same values each time that it runs."""
    select_node = node.as_select_node
    if select_node is None:
        return node.as_sql_table_node is not None
    return (
        _returns_rows_of_table(select_node.from_source)
        and not select_node.join_descs
        and not select_node.cte_sources
        and not select_node.where
        and not select_node.group_bys
        and not select_node.order_bys
        and select_node.limit is None
        and not select_node.distinct
        and all(
            column.expr.is_deterministic and not column.expr.lineage.function_exprs
            # Raw SQL could have a function with random values.
            and not any("(" in string_expr.sql_expr for string_expr in column.expr.lineage.string_exprs)
            for column in select_node.select_columns
        )
    )


class _PlainCteInlinerVisitor(SqlPlanNodeVisitor[SqlPlanNode]):
    def __init__(self) -> None:
        # The queries to use instead of a CTE, by the alias of the CTE.
        self._cte_alias_to_query: Mapping[str, SqlPlanNode] = {}

    @override
    def visit_cte_node(self, node: SqlCteNode) -> SqlPlanNode:
        return node.with_new_select(node.select_statement.accept(self))

    @override
    def visit_select_statement_node(self, node: SqlSelectStatementNode) -> SqlPlanNode:
        # The CTEs in this SELECT can't be read from outside of it.
        outer_cte_alias_to_query = self._cte_alias_to_query
        cte_sources = []
        for cte in node.cte_sources:
            query = cte.select_statement.accept(self)
            if _returns_rows_of_table(query):
                self._cte_alias_to_query = {**self._cte_alias_to_query, cte.cte_alias: query}
            else:
                cte_sources.append(cte.with_new_select(query))
        result = SqlSelectStatementNode.create(
            description=node.description,
            select_columns=node.select_columns,
            from_source=node.from_source.accept(self),
            from_source_alias=node.from_source_alias,
            cte_sources=tuple(cte_sources),
            join_descs=tuple(join.with_right_source(join.right_source.accept(self)) for join in node.join_descs),
            group_bys=node.group_bys,
            order_bys=node.order_bys,
            where=node.where,
            limit=node.limit,
            distinct=node.distinct,
        )
        self._cte_alias_to_query = outer_cte_alias_to_query
        return result

    @override
    def visit_table_node(self, node: SqlTableNode) -> SqlPlanNode:
        return self._cte_alias_to_query.get(node.sql_table.sql, node)

    @override
    def visit_query_from_clause_node(self, node: SqlSelectTextNode) -> SqlPlanNode:
        return node

    @override
    def visit_create_table_as_node(self, node: SqlCreateTableAsNode) -> SqlPlanNode:
        return SqlCreateTableAsNode.create(node.sql_table, parent_node=node.parent_node.accept(self))


class SqlPlainCteInliner(SqlPlanOptimizer):
    """Replaces a CTE that only selects columns of a table, so that each query that reads it can use the table itself.

    e.g. from

    WITH trips AS (SELECT trip_date AS day, fare FROM demo.trips)
    SELECT day, SUM(fare) AS fares FROM trips GROUP BY day

    to

    SELECT day, SUM(fare) AS fares FROM (SELECT trip_date AS day, fare FROM demo.trips) trips GROUP BY day

    Some databases, such as PostgreSQL, store the rows of a CTE that's read more than once. They would then copy the whole
    table, even if each query that reads the CTE has a filter.
    """

    @override
    def optimize(self, node: SqlPlanNode) -> SqlPlanNode:
        return node.accept(_PlainCteInlinerVisitor())
