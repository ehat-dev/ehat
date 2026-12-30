from __future__ import annotations

import logging
from collections import defaultdict
from typing import Dict, FrozenSet, List, Set, Tuple

from metricflow_semantics.sql.sql_exprs import SqlExpressionTreeLineage
from metricflow_semantics.toolkit.mf_logging.lazy_formattable import LazyFormat
from typing_extensions import override

from metricflow.sql.optimizer.column_pruning.cte_alias_to_cte_node_mapping import SqlCteAliasMappingLookup
from metricflow.sql.optimizer.column_pruning.node_to_column_alias_maping import NodeToColumnAliasMapping
from metricflow.sql.sql_ctas_node import SqlCreateTableAsNode
from metricflow.sql.sql_cte_node import SqlCteAliasMapping, SqlCteNode
from metricflow.sql.sql_plan import (
    SqlPlanNode,
    SqlPlanNodeVisitor,
    SqlSelectColumn,
)
from metricflow.sql.sql_select_node import SqlSelectStatementNode
from metricflow.sql.sql_select_text_node import SqlSelectTextNode
from metricflow.sql.sql_table_node import SqlTableNode

logger = logging.getLogger(__name__)


class SqlMapRequiredColumnAliasesVisitor(SqlPlanNodeVisitor[None]):
    """To aid column pruning, traverse the SQL-query representation DAG and map the SELECT columns needed at each node.

    For example, the query:

        -- SELECT node_id="select_0"
        SELECT source_0.col_0 AS col_0_renamed
        FROM (
            -- SELECT node_id="select_1
            SELECT
                example_table.col_0
                example_table.col_1
            FROM example_table_0
        ) source_0

    would generate the mapping:

        {
            "select_0": {"col_0"},
            "select_1": {"col_0"),
        }

    The mapping can be later used to rewrite the query to:

        SELECT source_0.col_0 AS col_0_renamed
        FROM (
            SELECT
                example_table.col_0
            FROM example_table_0
        ) source_0
    """

    def __init__(
        self,
        start_node: SqlPlanNode,
        required_column_aliases_in_start_node: FrozenSet[str],
        cte_alias_mapping_lookup: SqlCteAliasMappingLookup,
    ) -> None:
        """Initializer.

        Args:
            start_node: The node where the traversal by this visitor will start.
            required_column_aliases_in_start_node: The column aliases at the `start_node` that are required.
        """
        # Stores the mapping of the SQL node to the required column aliases. This will be updated as the visitor
        # traverses the SQL-query representation DAG.
        self._current_required_column_alias_mapping = NodeToColumnAliasMapping()
        self._current_required_column_alias_mapping.add_aliases(start_node, required_column_aliases_in_start_node)

        # Helps lookup the CTE node associated with a given CTE alias. A member variable is needed as any node in the
        # SQL DAG can reference a CTE.
        self._cte_node_lookup = cte_alias_mapping_lookup

        # Tracks root nodes seeded at traversal start (and direct CTAS parents) so empty or unmatched initial aliases
        # at the top-level output fail loudly rather than silently truncating output columns.
        self._root_nodes: Set[SqlPlanNode] = {start_node}

        # A shared CTE only needs to be revisited when a consumer requests additional columns.
        self._propagated_cte_aliases: Dict[SqlCteNode, FrozenSet[str]] = {}

    def _search_for_expressions(
        self, select_node: SqlSelectStatementNode, pruned_select_columns: Tuple[SqlSelectColumn, ...]
    ) -> SqlExpressionTreeLineage:
        """Returns the expressions used in the immediate select statement.

        i.e. this does not return expressions used in sub-queries. pruned_select_columns needs to be passed in since the
        node may have the select columns pruned.
        """
        all_expr_search_results: List[SqlExpressionTreeLineage] = []

        for select_column in pruned_select_columns:
            all_expr_search_results.append(select_column.expr.lineage)

        for join_description in select_node.join_descs:
            if join_description.on_condition:
                all_expr_search_results.append(join_description.on_condition.lineage)

        for group_by in select_node.group_bys:
            all_expr_search_results.append(group_by.expr.lineage)

        for order_by in select_node.order_bys:
            all_expr_search_results.append(order_by.expr.lineage)

        if select_node.where:
            all_expr_search_results.append(select_node.where.lineage)

        return SqlExpressionTreeLineage.merge_iterable(all_expr_search_results)

    @override
    def visit_cte_node(self, node: SqlCteNode) -> None:
        select_statement = node.select_statement
        required_column_aliases_in_this_node = self._current_required_column_alias_mapping.get_aliases(node)
        if self._propagated_cte_aliases.get(node) == required_column_aliases_in_this_node:
            return
        self._propagated_cte_aliases[node] = required_column_aliases_in_this_node
        self._current_required_column_alias_mapping.add_aliases(select_statement, required_column_aliases_in_this_node)
        # Visit parent nodes.
        select_statement.accept(self)

    def _visit_select_parents(self, node: SqlSelectStatementNode) -> None:
        """Visit FROM/JOIN sources before CTE definitions (in reverse order) so consumers tag CTEs first."""
        node.from_source.accept(self)
        for join_desc in node.join_descs:
            join_desc.right_source.accept(self)
        # SQL CTEs can only reference earlier CTEs in the WITH clause, so visiting in reverse order ensures
        # downstream CTE consumers tag upstream CTEs before the upstream CTEs are traversed.
        for cte_source in reversed(node.cte_sources):
            cte_source.accept(self)

    def _record_required_column_aliases_in_potential_cte(
        self,
        cte_alias_mapping: SqlCteAliasMapping,
        source_node: SqlPlanNode,
        column_aliases: Set[str],
    ) -> None:
        """If `source_node` references a CTE, record required aliases (re-visiting if already visited)."""
        if not column_aliases:
            return
        sql_table_node = source_node.as_sql_table_node
        if sql_table_node is None or sql_table_node.sql_table.schema_name is not None:
            return

        cte_node = cte_alias_mapping.get_cte_node_for_alias(sql_table_node.sql_table.table_name)
        if cte_node is None:
            return

        self._current_required_column_alias_mapping.add_aliases(cte_node, column_aliases)
        if cte_node in self._propagated_cte_aliases:
            cte_node.accept(self)

    def visit_select_statement_node(self, node: SqlSelectStatementNode) -> None:
        """Based on required column aliases for this SELECT, figure out required column aliases in parents."""
        cte_alias_mapping = self._cte_node_lookup.get_cte_alias_mapping(node)

        initial_required_column_aliases_in_this_node = self._current_required_column_alias_mapping.get_aliases(node)

        # Never hide an invalid root projection by selecting an arbitrary column.
        if not node.select_columns or (
            node in self._root_nodes
            and not any(
                column.column_alias in initial_required_column_aliases_in_this_node for column in node.select_columns
            )
        ):
            raise RuntimeError(
                "No columns are required in this node - this indicates a bug in this visitor or in the inputs."
            )

        # If this SELECT statement uses DISTINCT, all columns are required as removing them would change the meaning of
        # the query.
        updated_required_column_aliases_in_this_node = set(initial_required_column_aliases_in_this_node)
        if node.distinct:
            updated_required_column_aliases_in_this_node.update(
                {select_column.column_alias for select_column in node.select_columns}
            )

        # Any columns in the group by also need to be kept to have a correct query.
        updated_required_column_aliases_in_this_node.update(
            {group_by_select_column.column_alias for group_by_select_column in node.group_bys}
        )

        # ORDER BY can name a projection in this SELECT, e.g. created_at AS sort_key.
        # Opaque ordering without dependency metadata can reference any output alias.
        for order_by in node.order_bys:
            lineage = order_by.expr.lineage
            updated_required_column_aliases_in_this_node.update(
                reference.column_alias for reference in lineage.column_alias_reference_exprs
            )
            for string_expr in lineage.string_exprs:
                if string_expr.used_columns is None:
                    updated_required_column_aliases_in_this_node.update(
                        column.column_alias for column in node.select_columns
                    )
                else:
                    updated_required_column_aliases_in_this_node.update(string_expr.used_columns)

        updated_required_column_aliases_in_this_node.update(
            node.missing_aggregate_aliases(updated_required_column_aliases_in_this_node)
        )

        required_select_columns_in_this_node = tuple(
            select_column
            for select_column in node.select_columns
            if select_column.column_alias in updated_required_column_aliases_in_this_node
        )
        if not required_select_columns_in_this_node:
            # Keep a nonempty projection on an unused CTE or the unreferenced side of a CROSS JOIN.
            required_select_columns_in_this_node = node.select_columns[:1]
            updated_required_column_aliases_in_this_node.add(node.select_columns[0].column_alias)

        logger.debug(
            LazyFormat(
                "Tagging column aliases in parent nodes given what's required in this node",
                this_node=node,
                initial_required_column_aliases_in_this_node=list(initial_required_column_aliases_in_this_node),
                updated_required_column_aliases_in_this_node=list(updated_required_column_aliases_in_this_node),
            )
        )
        # Re-tag with any aliases added for DISTINCT, GROUP BY, ungrouped aggregates, or empty-reference fallback.
        self._current_required_column_alias_mapping.add_aliases(node, updated_required_column_aliases_in_this_node)

        # Based on the expressions in this select statement, figure out what column aliases are needed in the sources of
        # this query (i.e. tables or sub-queries in the FROM or JOIN clauses).
        exprs_used_in_this_node = self._search_for_expressions(node, required_select_columns_in_this_node)

        # If any of the string expressions don't have context on what columns are used in the expression, then it's
        # impossible to know what columns can be pruned from the parent sources. Tag all columns in parents as required.
        if any(string_expr.used_columns is None for string_expr in exprs_used_in_this_node.string_exprs):
            nodes_to_retain_all_columns = (node.from_source,) + tuple(
                join_desc.right_source for join_desc in node.join_descs
            )

            for node_to_retain_all_columns in nodes_to_retain_all_columns:
                nearest_select_columns = node_to_retain_all_columns.nearest_select_columns(cte_alias_mapping)
                aliases_to_retain = {select_column.column_alias for select_column in nearest_select_columns or ()}
                if aliases_to_retain:
                    self._current_required_column_alias_mapping.add_aliases(
                        node=node_to_retain_all_columns, column_aliases=aliases_to_retain
                    )
                    self._record_required_column_aliases_in_potential_cte(
                        cte_alias_mapping=cte_alias_mapping,
                        source_node=node_to_retain_all_columns,
                        column_aliases=aliases_to_retain,
                    )
            # TODO: TBD - may be necessary to mark columns in all visible CTEs since a string can reference anything.
            self._visit_select_parents(node)
            return

        # Create a mapping from the source alias to the column aliases needed from the corresponding source.
        source_alias_to_required_column_aliases: Dict[str, Set[str]] = defaultdict(set)
        for column_reference_expr in exprs_used_in_this_node.column_reference_exprs:
            column_reference = column_reference_expr.col_ref
            source_alias_to_required_column_aliases[column_reference.table_alias].add(column_reference.column_name)

        logger.debug(
            LazyFormat(
                "Collected required column names from sources",
                source_alias_to_required_column_aliases=source_alias_to_required_column_aliases,
            )
        )
        # Appropriately tag the columns required in the parent nodes.
        if node.from_source_alias in source_alias_to_required_column_aliases:
            aliases_required_in_parent = source_alias_to_required_column_aliases[node.from_source_alias]
            self._current_required_column_alias_mapping.add_aliases(
                node=node.from_source, column_aliases=aliases_required_in_parent
            )
            self._record_required_column_aliases_in_potential_cte(
                cte_alias_mapping=cte_alias_mapping,
                source_node=node.from_source,
                column_aliases=aliases_required_in_parent,
            )
        for join_desc in node.join_descs:
            if join_desc.right_source_alias in source_alias_to_required_column_aliases:
                aliases_required_in_parent = source_alias_to_required_column_aliases[join_desc.right_source_alias]
                self._current_required_column_alias_mapping.add_aliases(
                    node=join_desc.right_source, column_aliases=aliases_required_in_parent
                )
                self._record_required_column_aliases_in_potential_cte(
                    cte_alias_mapping=cte_alias_mapping,
                    source_node=join_desc.right_source,
                    column_aliases=aliases_required_in_parent,
                )

        # Find instances where a column alias is referenced without a table alias. The two cases are:
        # * String expressions like`col_0 + col_1` where a string is used instead of the corresponding SQL object.
        # * `SqlColumnAliasReferenceExpression` - e.g. `SELECT col_0` instead of `SELECT table_0.col_0`
        column_aliases_to_retain: Set[str] = set()
        for string_expr in exprs_used_in_this_node.string_exprs:
            if string_expr.used_columns:
                column_aliases_to_retain.update(column_alias for column_alias in string_expr.used_columns)

        for unqualified_column_reference_expr in exprs_used_in_this_node.column_alias_reference_exprs:
            column_aliases_to_retain.add(unqualified_column_reference_expr.column_alias)

        # Assume those column aliases are needed from all sources as it may not be possible to know which source it
        # comes from based on the SQL (e.g. if a query reads from two tables, you would need to know the table schema
        # to know which table the column resides)
        if column_aliases_to_retain:
            for node_to_retain_columns in (node.from_source,) + tuple(
                join_desc.right_source for join_desc in node.join_descs
            ):
                self._current_required_column_alias_mapping.add_aliases(
                    node_to_retain_columns, column_aliases_to_retain
                )
                self._record_required_column_aliases_in_potential_cte(
                    cte_alias_mapping=cte_alias_mapping,
                    source_node=node_to_retain_columns,
                    column_aliases=column_aliases_to_retain,
                )

        # Visit recursively.
        self._visit_select_parents(node)
        return

    def visit_table_node(self, node: SqlTableNode) -> None:
        """There are no SELECT columns in this node, so pruning cannot apply."""
        return

    def visit_query_from_clause_node(self, node: SqlSelectTextNode) -> None:
        """Pruning cannot be done here since this is an arbitrary user-provided SQL query."""
        return

    @override
    def visit_create_table_as_node(self, node: SqlCreateTableAsNode) -> None:  # noqa: D102
        if node in self._root_nodes:
            self._root_nodes.add(node.parent_node)
        required_column_aliases_in_this_node = self._current_required_column_alias_mapping.get_aliases(node)
        self._current_required_column_alias_mapping.add_aliases(node.parent_node, required_column_aliases_in_this_node)
        node.parent_node.accept(self)

    @property
    def required_column_alias_mapping(self) -> NodeToColumnAliasMapping:
        """Return the column aliases required at each node as determined after traversal."""
        return self._current_required_column_alias_mapping
