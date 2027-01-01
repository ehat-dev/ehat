from __future__ import annotations

import logging
from typing import Dict, FrozenSet, Mapping, Optional, Sequence, Set, Tuple

from ehat_semantics.sql.sql_exprs import SqlColumnReference
from ehat_semantics.sql.sql_join_type import SqlJoinType

from ehat.sql.condition_columns import find_columns_with_value, parse_sql_expression
from ehat.sql.sql_cte_node import SqlCteNode
from ehat.sql.sql_plan import SqlPlanNode
from ehat.sql.sql_select_node import SqlSelectStatementNode

logger = logging.getLogger(__name__)

# The table aliases to go through to get to a column, and the name of the column,
# e.g. `a.x` for `SELECT a.x AS y FROM (...) a` -> `("a", "x")`.
ColumnPath = Tuple[str, ...]


class NeverNullColumnFinder:
    """Finds columns of a SELECT that can't be NULL because of a filter or an inner join.

    A filter on the day also counts for the month, as both come from the same column. It's fine to miss a column, as
    the SQL is then only longer.
    """

    def __init__(self, cte_nodes: Sequence[SqlCteNode]) -> None:  # noqa: D107
        self._cte_alias_to_select: Mapping[str, SqlPlanNode] = {
            cte_node.cte_alias: cte_node.select_statement for cte_node in cte_nodes
        }

    def are_never_null(self, select_node: SqlSelectStatementNode, column_names: Sequence[str]) -> bool:
        """Return whether none of the given output columns can be NULL."""
        never_null_paths = self._find_never_null_paths(select_node)
        return all(self._find_path(select_node, column_name) in never_null_paths for column_name in column_names)

    def _find_select(self, source: SqlPlanNode) -> Optional[SqlSelectStatementNode]:
        table_node = source.as_sql_table_node
        if table_node is not None and table_node.sql_table.schema_name is None:
            source = self._cte_alias_to_select.get(table_node.sql_table.table_name, source)
        return source.as_select_node

    def _find_path(self, select_node: SqlSelectStatementNode, column_name: str) -> ColumnPath:
        """Follow an output column to the first step that calculates it. Rounding a time to a grain doesn't count."""
        for select_column in select_node.select_columns:
            if select_column.column_alias == column_name:
                expression = parse_sql_expression(select_column.expr)
                if expression is not None and expression.key == "datetrunc":
                    expression = expression.this
                if expression is not None and expression.key == "column":
                    source_column = SqlColumnReference(expression.text("table"), expression.text("this"))
                    return self._find_path_in_sources(select_node, source_column) or (column_name,)
        return (column_name,)

    def _find_path_in_sources(
        self, select_node: SqlSelectStatementNode, column: SqlColumnReference
    ) -> Optional[ColumnPath]:
        sources: Dict[str, SqlPlanNode] = {select_node.from_source_alias: select_node.from_source}
        sources.update({join_desc.right_source_alias: join_desc.right_source for join_desc in select_node.join_descs})
        # A filter can leave out the table if there is only one.
        alias = column.table_alias or (select_node.from_source_alias if len(sources) == 1 else "")
        source = sources.get(alias)
        if source is None:
            return None
        source_select = self._find_select(source)
        return (alias,) + (
            self._find_path(source_select, column.column_name) if source_select else (column.column_name,)
        )

    def _find_never_null_paths(self, select_node: SqlSelectStatementNode) -> FrozenSet[ColumnPath]:
        conditions = [select_node.where]
        # Other joins can add rows in which all columns of these are NULL.
        sources_with_rows = [(select_node.from_source_alias, select_node.from_source)]
        for join_desc in select_node.join_descs:
            if join_desc.join_type is SqlJoinType.INNER:
                conditions.append(join_desc.on_condition)
                sources_with_rows.append((join_desc.right_source_alias, join_desc.right_source))
            elif join_desc.join_type is SqlJoinType.FULL_OUTER:
                conditions = [select_node.where]
                sources_with_rows = []

        paths: Set[ColumnPath] = set()
        for condition in conditions:
            for column in find_columns_with_value(condition) if condition else ():
                path = self._find_path_in_sources(select_node, column)
                if path is not None:
                    paths.add(path)
        for alias, source in sources_with_rows:
            source_select = self._find_select(source)
            if source_select is not None:
                paths.update((alias,) + path for path in self._find_never_null_paths(source_select))
        return frozenset(paths)
