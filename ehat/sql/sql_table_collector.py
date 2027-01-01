from __future__ import annotations

import logging
import re

import sqlglot
from ehat_semantics.errors.error_classes import InvalidQueryException
from ehat_semantics.sql.sql_exprs import SqlExpressionNode
from sqlglot import expressions as sqlglot_expressions
from sqlglot.errors import ErrorLevel, SqlglotError
from typing_extensions import override

from ehat.protocols.sql_client import SqlEngine
from ehat.sql.sql_ctas_node import SqlCreateTableAsNode
from ehat.sql.sql_cte_node import SqlCteNode
from ehat.sql.sql_plan import SqlPlan, SqlPlanNode, SqlPlanNodeVisitor
from ehat.sql.sql_select_node import SqlSelectStatementNode
from ehat.sql.sql_select_text_node import SqlSelectTextNode
from ehat.sql.sql_table_node import SqlTableNode

logger = logging.getLogger(__name__)

# SQL text needs one of these words to read a table, e.g. `country IN (SELECT country FROM analytics.regions)`. Text
# without them, which is most of it, doesn't need to be parsed. DuckDB allows `FROM` without `SELECT`, and some engines
# allow `country IN (TABLE analytics.regions)`.
_SUBQUERY_WORD = re.compile(r"\b(SELECT|FROM|TABLE)\b", re.IGNORECASE)


class SqlTableCollector(SqlPlanNodeVisitor[None]):
    """Collects the tables that a plan reads, in the order that they're first used. Names of CTEs are not included.

    This includes the tables in SQL text that the manifest or a filter has, such as a subquery in `expr`.
    """

    def __init__(self, sql_engine: SqlEngine) -> None:  # noqa: D107
        self._sqlglot_dialect = sql_engine.value.lower()
        self._visited_nodes: set[SqlPlanNode] = set()
        self._cte_aliases: set[str] = set()
        # Used as an ordered set.
        self._tables: dict[str, None] = {}

    def collect(self, sql_plan: SqlPlan) -> tuple[str, ...]:
        """Return the names as they are in the SQL, e.g. `analytics.fct_bookings`."""
        sql_plan.render_node.accept(self)
        return tuple(table for table in self._tables if table not in self._cte_aliases)

    def _visit_parents(self, node: SqlPlanNode) -> None:
        for parent_node in node.parent_nodes:
            if parent_node not in self._visited_nodes:
                self._visited_nodes.add(parent_node)
                parent_node.accept(self)

    def _add_tables_in_text(self, sql: str) -> None:
        """Add the tables in the text, or raise an error if there could be a table that this can't find.

        Leaving out a table could let a query read one that the caller doesn't know about.
        """
        if _SUBQUERY_WORD.search(sql) is None:
            return
        error = InvalidQueryException("Can't determine the tables in the SQL text of a filter or `expr`")
        try:
            expression = sqlglot.parse_one(sql, read=self._sqlglot_dialect, error_level=ErrorLevel.RAISE)
        except SqlglotError as sqlglot_error:
            raise error from sqlglot_error
        # SQLGlot doesn't parse the text of some statements, e.g. `EXPLAIN SELECT * FROM analytics.regions`.
        if expression.find(sqlglot_expressions.Command) is not None:
            raise error
        cte_aliases = {cte.alias for cte in expression.find_all(sqlglot_expressions.CTE)}
        for table in expression.find_all(sqlglot_expressions.Table):
            match table.this:
                case sqlglot_expressions.Identifier():
                    if table.db or table.name not in cte_aliases:
                        name = ".".join(part.sql(dialect=self._sqlglot_dialect) for part in table.parts)
                        self._tables.setdefault(name)
                case sqlglot_expressions.GenerateSeries() | sqlglot_expressions.Explode():
                    # These only use their arguments, e.g. `range(10)`.
                    pass
                case _:
                    # Other functions can read a table, e.g. `query_table('analytics.regions')`.
                    raise error

    @override
    def visit_select_statement_node(self, node: SqlSelectStatementNode) -> None:
        self._visit_parents(node)
        expressions: list[SqlExpressionNode] = [
            *(column.expr for column in (*node.select_columns, *node.group_bys)),
            *(order_by.expr for order_by in node.order_bys),
        ]
        expressions.extend(join.on_condition for join in node.join_descs if join.on_condition is not None)
        if node.where is not None:
            expressions.append(node.where)
        for expression in expressions:
            for string_expression in expression.lineage.string_exprs:
                self._add_tables_in_text(string_expression.sql_expr)

    @override
    def visit_table_node(self, node: SqlTableNode) -> None:
        self._tables.setdefault(node.sql_table.sql)

    @override
    def visit_query_from_clause_node(self, node: SqlSelectTextNode) -> None:
        self._add_tables_in_text(node.select_query)

    @override
    def visit_create_table_as_node(self, node: SqlCreateTableAsNode) -> None:
        self._visit_parents(node)

    @override
    def visit_cte_node(self, node: SqlCteNode) -> None:
        self._cte_aliases.add(node.cte_alias)
        self._visit_parents(node)
