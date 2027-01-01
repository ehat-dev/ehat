from __future__ import annotations

import logging
from typing import FrozenSet, List, Optional

import sqlglot
from ehat_semantics.sql.sql_exprs import SqlExpressionNode
from ehat_semantics.sql.sql_join_type import SqlJoinType
from sqlglot import expressions as exp
from sqlglot.errors import SqlglotError
from typing_extensions import override

from ehat.sql.optimizer.sql_query_plan_optimizer import SqlPlanOptimizer
from ehat.sql.render.expr_renderer import DefaultSqlExpressionRenderer
from ehat.sql.sql_ctas_node import SqlCreateTableAsNode
from ehat.sql.sql_cte_node import SqlCteNode
from ehat.sql.sql_plan import SqlPlanNode, SqlPlanNodeVisitor
from ehat.sql.sql_select_node import SqlJoinDescription, SqlSelectStatementNode
from ehat.sql.sql_select_text_node import SqlSelectTextNode
from ehat.sql.sql_table_node import SqlTableNode

logger = logging.getLogger(__name__)

# These are never true if one of the two sides is NULL. For others, e.g. `x IN (y, z)`, only `x` counts.
_COMPARISON_KEYS = frozenset(("eq", "neq", "gt", "gte", "lt", "lte"))
_TEST_KEYS = frozenset(("in", "between", "like", "ilike"))
# The value of these is NULL if one of the parts is NULL.
_NULL_IF_PART_IS_NULL_KEYS = frozenset(
    ("paren", "cast", "datetrunc", "timestamptrunc", "neg", "add", "sub", "mul", "div", "lower", "upper")
)


def _tables_that_make_null(expression: Optional[exp.Expr]) -> FrozenSet[str]:
    """Return the tables for which the value is NULL if all columns of the table are NULL."""
    if expression is None:
        return frozenset()
    if expression.key == "column":
        return frozenset((expression.text("table"),))
    if expression.key in _NULL_IF_PART_IS_NULL_KEYS:
        return _tables_that_make_null(expression.args.get("this")) | _tables_that_make_null(
            expression.args.get("expression")
        )
    return frozenset()


def _tables_with_match(condition: exp.Expr) -> FrozenSet[str]:
    """Return the tables for which the condition is never true if all columns of the table are NULL.

    e.g. `stations.neighborhood = 'n1' AND (riders.age > 20 OR trips.fare > 5)` -> `stations`
    """
    key = condition.key
    if key == "paren":
        return _tables_with_match(condition.this)
    if key == "and":
        return _tables_with_match(condition.this) | _tables_with_match(condition.expression)
    if key == "or":
        return _tables_with_match(condition.this) & _tables_with_match(condition.expression)
    if key in _COMPARISON_KEYS:
        return _tables_that_make_null(condition.this) | _tables_that_make_null(condition.expression)
    if key in _TEST_KEYS:
        return _tables_that_make_null(condition.this)
    if key == "not" and condition.this.key == "is" and condition.this.expression.key == "null":
        return _tables_that_make_null(condition.this.this)
    return frozenset()


def _find_tables_with_match(condition: Optional[SqlExpressionNode]) -> FrozenSet[str]:
    if condition is None:
        return frozenset()
    sql = DefaultSqlExpressionRenderer().render_sql_expr(condition).sql
    # In some engines, a backslash in a string changes where the string ends.
    if "\\" in sql:
        return frozenset()
    try:
        return _tables_with_match(sqlglot.parse_one(sql))
    except SqlglotError:
        logger.debug("Can't read a condition, so the joins stay the same", exc_info=True)
        return frozenset()


class SqlInnerJoinVisitor(SqlPlanNodeVisitor[SqlPlanNode]):
    """See `SqlInnerJoinOptimizer`."""

    @override
    def visit_cte_node(self, node: SqlCteNode) -> SqlPlanNode:
        return node.with_new_select(node.select_statement.accept(self))

    @override
    def visit_select_statement_node(self, node: SqlSelectStatementNode) -> SqlPlanNode:
        tables_with_match = _find_tables_with_match(node.where) if node.join_descs else frozenset()
        join_descs: List[SqlJoinDescription] = []
        # The condition of an inner join can need the row of an earlier join, so this starts with the last one.
        for join_desc in reversed(node.join_descs):
            join_type = join_desc.join_type
            if join_type is SqlJoinType.LEFT_OUTER and join_desc.right_source_alias in tables_with_match:
                join_type = SqlJoinType.INNER
            if join_type is SqlJoinType.INNER:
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
