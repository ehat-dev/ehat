from __future__ import annotations

import dataclasses
import itertools
import logging
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence, Set
from dataclasses import dataclass

from ehat_semantics.sql.reserved_words import RESERVED_WORDS_AND_USER
from ehat_semantics.sql.sql_exprs import (
    SqlColumnReference,
    SqlColumnReferenceExpression,
    SqlColumnReplacements,
    SqlExpressionNode,
)
from ehat_semantics.sql.sql_join_type import SqlJoinType
from ehat_semantics.sql.sql_table import SqlTable
from typing_extensions import override

from ehat.sql.optimizer.sql_query_plan_optimizer import SqlPlanOptimizer
from ehat.sql.sql_cte_node import SqlCteNode
from ehat.sql.sql_plan import SqlPlanNode, SqlPlanNodeVisitor
from ehat.sql.sql_select_node import SqlJoinDescription, SqlSelectStatementNode
from ehat.sql.sql_select_text_node import SqlSelectTextNode
from ehat.sql.sql_table_node import SqlTableNode

logger = logging.getLogger(__name__)

# PostgreSQL cuts names at 63 characters. This leaves room for a number, e.g. `_12`.
_MAX_NAME_LENGTH = 58

# Leave out some of the columns or tables in a name if it would be longer than this.
_READABLE_NAME_LENGTH = 45
_READABLE_VALUES_LENGTH = 30

# Matches each name in raw SQL, e.g. `trips.fare > 10` -> `trips`, `fare`. Also matches keywords and words in string
# literals, which only means that a few more names are avoided.
IDENTIFIER_REGEX = re.compile(r"[^\W\d]\w*")

# Lines in descriptions that name an internal step or repeat what the SQL below them already says.
_UNHELPFUL_COMMENT_REGEX = re.compile(
    # The list of columns can span lines, e.g. "Select: [\n  'a',\n  'b',\n]".
    r"^(?:Select: \[[^\]]*\]"
    r"|Read From CTE For node_id=.*"
    r"|Write to (?:DataTable|Table)"
    r"|Aggregate Inputs for Simple Metrics"
    r"|Compute Metrics via Expressions"
    r"|Compute Conditional Simple Metrics"
    r"|Join Standard Outputs"
    r"|Constrain Output with WHERE"
    r"|Constrain Time Range to \[.*"
    r"|Join on (?:MIN|MAX)\(.*"
    r"|Change Column Aliases"
    r"|Metric Time Dimension '.*"
    r"|Read From Time Spine '.*"
    r"|Combine Aggregated Outputs"
    r"|Join to (?:Time Spine|Custom Granularity) Dataset"
    r"|Window Function for Metric Re-aggregation"
    r"|Re-aggregate Metric via Group By"
    r"|Add column with generated UUID"
    r"|Remove Duplicate Times"
    r"|Order By \[.*)$\n?",
    flags=re.MULTILINE,
)


@dataclass(frozen=True)
class _SourceContents:
    """What a table or a SELECT holds, for naming it and the queries that read from it."""

    # The name of the source by itself.
    name: str
    # The table that the rows or the aggregated values came from.
    table_name: str
    # Columns with aggregated values. Columns that it's grouped by aren't included.
    value_columns: Set[str] = frozenset()
    # Whether there's a row for each row in the table, as opposed to a row for each group.
    has_table_rows: bool = True
    # What to call values that are aggregated from this, if there's something better than the name of the column.
    value_names: tuple[str, ...] = ()
    # Names to use instead of a number if the name is taken.
    other_names: tuple[str, ...] = ()


@dataclass(frozen=True)
class _NamedNode:
    """A node where the names were replaced, along with what it holds."""

    node: SqlPlanNode
    contents: _SourceContents


def _clean_description(description: str) -> str:
    """Remove lines that repeat, or that don't help to understand the SQL."""
    return "\n".join(dict.fromkeys(_UNHELPFUL_COMMENT_REGEX.sub("", description).splitlines()))


def expressions_in_select(node: SqlSelectStatementNode) -> Sequence[SqlExpressionNode]:
    """Return the expressions in all clauses of the SELECT, without the ones in its sources."""
    return (
        *(column.expr for column in node.select_columns),
        *(join.on_condition for join in node.join_descs if join.on_condition),
        *((node.where,) if node.where else ()),
        *(column.expr for column in node.group_bys),
        *(order_by.expr for order_by in node.order_bys),
    )


def _names_in_expression(expr: SqlExpressionNode) -> Set[str]:
    """Return the names of the columns in the expression, and all words in the parts that are raw SQL."""
    lineage = expr.lineage
    return {
        *(ref.col_ref.column_name for ref in lineage.column_reference_exprs),
        *(ref.column_alias for ref in lineage.column_alias_reference_exprs),
        *(name for string_expr in lineage.string_exprs for name in IDENTIFIER_REGEX.findall(string_expr.sql_expr)),
    }


def _names_in_query(node: SqlPlanNode, cte_aliases: Set[str]) -> Iterable[str]:
    """Return the names of all columns and tables in the query, but not the aliases of tables and CTEs."""
    select_node, table_node = node.as_select_node, node.as_sql_table_node
    if select_node is not None:
        yield from (column.column_alias for column in select_node.select_columns)
        for expr in expressions_in_select(select_node):
            yield from _names_in_expression(expr)
    elif table_node is not None and table_node.sql_table.sql not in cte_aliases:
        yield table_node.sql_table.table_name
    for parent_node in node.parent_nodes:
        yield from _names_in_query(parent_node, cte_aliases)


def selects_in_query(node: SqlPlanNode) -> Iterator[SqlSelectStatementNode]:
    """Return all SELECTs, e.g. also the ones in subqueries."""
    if node.as_select_node is not None:
        yield node.as_select_node
    for parent_node in node.parent_nodes:
        yield from selects_in_query(parent_node)


def _short_name(column_name: str) -> str:
    """Return the last part of a column name, e.g. `metric_time__day` -> `day`, `__trips` -> `trips`."""
    return column_name.strip("_").split("__")[-1]


def _join_names(prefix: str, names: Iterable[str], max_length: int = _READABLE_NAME_LENGTH) -> str:
    """List names after the prefix, e.g. `trips_by_day_station_and_city`, or `trips_by_day_and_more` if it's long."""
    unique_names = tuple(dict.fromkeys(names))
    for shown_count in range(len(unique_names), 0, -1):
        shown = unique_names[:shown_count]
        if shown_count < len(unique_names):
            shown += ("more",)
        joined = prefix + "_and_".join(x for x in ("_".join(shown[:-1]), shown[-1]) if x)
        if len(joined) <= max_length or shown_count == 1:
            return joined
    return prefix


def _describe_select(node: SqlSelectStatementNode, sources: Mapping[str, _SourceContents]) -> _SourceContents:
    """Describe what a SELECT returns, given what's in its sources (by the alias in the SELECT)."""
    has_aggregates = any(column.expr.lineage.contains_aggregate_exprs for column in node.select_columns)
    # Without aggregates, GROUP BY only removes duplicates, so an input with aggregated values still has them.
    grouped_columns = {column.column_alias for column in node.group_bys} if has_aggregates else set()
    joined_columns = {
        ref.col_ref
        for join in node.join_descs
        if join.on_condition
        for ref in join.on_condition.lineage.column_reference_exprs
    }
    input_value_columns = {name for source in sources.values() for name in source.value_columns}
    value_columns: list[str] = []
    # Aliases of the sources that have the values, and of the sources that add more than the columns to join on.
    value_aliases: list[str] = []
    main_aliases: list[str] = []
    for column in node.select_columns:
        lineage = column.expr.lineage
        col_refs = tuple(x.col_ref for x in lineage.column_reference_exprs if x.col_ref.table_alias in sources)
        value_refs = tuple(x for x in col_refs if x.column_name in sources[x.table_alias].value_columns)
        if column.column_alias not in grouped_columns and (
            lineage.contains_aggregate_exprs
            or value_refs
            or (lineage.string_exprs and not input_value_columns.isdisjoint(_names_in_expression(column.expr)))
        ):
            value_columns.append(column.column_alias)
        value_aliases.extend(x.table_alias for x in value_refs)
        main_aliases.extend(x.table_alias for x in col_refs if x not in joined_columns)

    # Columns to group by come before the columns to aggregate, so the last column is from the table that's measured.
    main_alias = (node.from_source_alias, *main_aliases)[-1]
    if sources[main_alias].has_table_rows and all(
        join.join_type in (SqlJoinType.LEFT_OUTER, SqlJoinType.SEMI) or join.only_for_lookups
        for join in node.join_descs
    ):
        # These joins only add columns to the rows on the left.
        main_alias = node.from_source_alias
    main = sources[main_alias]
    lookup_aliases = {join.right_source_alias for join in node.join_descs if join.only_for_lookups}
    others = tuple(
        x.table_name if x.has_table_rows else x.name
        for a, x in sources.items()
        if a != main_alias and a not in lookup_aliases
    )
    has_table_rows = (
        main.has_table_rows and not node.group_bys and not (node.distinct and not others) and not has_aggregates
    )
    table_name = main.table_name
    value_names: tuple[str, ...] = ()
    other_names = []
    if has_table_rows:
        if others:
            name = _join_names(f"{table_name}_with_", others)
        else:
            name = f"filtered_{table_name}" if node.where else f"{table_name}_rows"
    else:
        keys = tuple(
            _short_name(x.column_alias)
            for x in node.select_columns
            if x.column_alias not in value_columns and not x.expr.as_window_function_expression
        )
        if not value_columns:
            name = _join_names("distinct_", keys)
        else:
            value_sources = tuple(sources[alias] for alias in dict.fromkeys(value_aliases)) or (main,)
            table_name = value_sources[0].table_name
            if len(value_columns) > 1 and len(value_sources) > 1:
                value_names = tuple(dict.fromkeys(x for source in value_sources for x in source.value_names))
            elif len(value_columns) > 1:
                value_names = (table_name,)
            else:
                value_names = (main.value_names if main.has_table_rows else ()) or (_short_name(value_columns[0]),)
            values = _join_names("", value_names, max_length=_READABLE_VALUES_LENGTH)
            name = _join_names(f"{values}_by_", keys) if keys else f"overall_{values}"
            if len(value_sources) > 1:
                other_names.append(f"combined_{name}")
            elif not has_aggregates and (node.group_bys or node.distinct):
                other_names.append(f"distinct_{name}")
    if node.where and not name.startswith("filtered_"):
        other_names.append(f"filtered_{name}")
    return _SourceContents(
        name=name,
        table_name=table_name,
        value_columns=frozenset(value_columns),
        has_table_rows=has_table_rows,
        value_names=value_names,
        other_names=tuple(other_names),
    )


class _ReadableNameVisitor(SqlPlanNodeVisitor[_NamedNode]):
    """Replaces the names of tables and CTEs. Names are given in the order that the SQL is read."""

    def __init__(self, unavailable_names: Set[str], move_subqueries_to_ctes: bool) -> None:
        """Initializer.

        Args:
            unavailable_names: Names in lowercase that can't be used for a CTE or a subquery.
            move_subqueries_to_ctes: Whether to replace subqueries with CTEs in the outermost SELECT.
        """
        self._unavailable_names = set(unavailable_names)
        self._cte_alias_to_contents: dict[str, _SourceContents] = {}
        self._move_subqueries_to_ctes = move_subqueries_to_ctes
        # All CTEs, if subqueries are moved. A CTE is added after the ones that it reads from.
        self._ctes: list[SqlCteNode] = []
        self._is_in_outermost_select = True

    @staticmethod
    def _find_unused_name(names: Sequence[str], unavailable_names: Set[str]) -> str:
        """Return the first name that's available in any case, or the first one with a number, e.g. `trips_by_day_2`."""
        candidates = []
        for name in names:
            name = re.sub(r"\W+", "_", name, flags=re.ASCII).strip("_")
            name = f"t_{name}" if not name or name[0].isdigit() else name
            candidates.append(name[:_MAX_NAME_LENGTH].strip("_"))
        numbered_names = (f"{candidates[0]}_{number}" for number in itertools.count(2))
        return next(x for x in itertools.chain(candidates, numbered_names) if x.lower() not in unavailable_names)

    def _name_step(self, contents: _SourceContents, aliases_in_select: Set[str] = frozenset()) -> _SourceContents:
        """Return the contents with a name that's unique in the query, and not an alias in the SELECT that reads it."""
        name = self._find_unused_name(
            (contents.name, *contents.other_names), self._unavailable_names | aliases_in_select
        )
        self._unavailable_names.add(name.lower())
        return dataclasses.replace(contents, name=name)

    def _name_cte(self, node: SqlCteNode) -> SqlCteNode:
        select = node.select_statement.accept(self)
        contents = self._name_step(select.contents)
        self._cte_alias_to_contents[node.cte_alias] = contents
        cte = SqlCteNode.create(select.node, cte_alias=contents.name)
        self._ctes.append(cte)
        return cte

    @override
    def visit_cte_node(self, node: SqlCteNode) -> _NamedNode:
        return _NamedNode(self._name_cte(node), self._cte_alias_to_contents[node.cte_alias])

    @override
    def visit_table_node(self, node: SqlTableNode) -> _NamedNode:
        table = node.sql_table
        cte_contents = self._cte_alias_to_contents.get(table.table_name) if table.schema_name is None else None
        if cte_contents is not None:
            return _NamedNode(
                SqlTableNode.create(SqlTable(schema_name=None, table_name=cte_contents.name)), cte_contents
            )
        return _NamedNode(node, _SourceContents(name=table.table_name, table_name=table.table_name))

    @override
    def visit_query_from_clause_node(self, node: SqlSelectTextNode) -> _NamedNode:
        return _NamedNode(node, _SourceContents(name="source_rows", table_name="source"))

    @override
    def visit_select_statement_node(self, node: SqlSelectStatementNode) -> _NamedNode:
        is_outermost_select, self._is_in_outermost_select = self._is_in_outermost_select, False
        # The CTEs in this SELECT can't be read from outside of it.
        outer_cte_alias_to_contents = dict(self._cte_alias_to_contents)
        ctes = tuple(self._name_cte(cte) for cte in node.cte_sources)
        expressions = expressions_in_select(node)
        # An alias for a table can't be the same as a column that this SELECT refers to, as `trips` or `trips.fare` could
        # mean either. An output column is only in the way if a table alias is written out.
        unavailable_aliases = {name.lower() for expr in expressions for name in _names_in_expression(expr)}
        # BigQuery groups by the names of output columns.
        unavailable_aliases.update(column.column_alias.lower() for column in node.group_bys)
        if any(ref.should_render_table_alias for expr in expressions for ref in expr.lineage.column_reference_exprs):
            unavailable_aliases.update(column.column_alias.lower() for column in node.select_columns)

        sources: dict[str, _SourceContents] = {}
        new_source_nodes = []
        for alias, source_node, lookup_names in (
            (node.from_source_alias, node.from_source, ()),
            *((join.right_source_alias, join.right_source, join.only_for_lookups) for join in node.join_descs),
        ):
            source = source_node.accept(self)
            if lookup_names:
                # For `has_gift`, the names are `has_gift_lookup` for the related rows and `has_gift_values` for true and false.
                suffix = "lookup" if source_node.as_select_node is not None else "values"
                lookup_contents = dataclasses.replace(source.contents, name=f"{_join_names('', lookup_names)}_{suffix}")
                source = dataclasses.replace(source, contents=lookup_contents)
            new_source_node = source.node
            aliases_in_select = {other.name.lower() for other in sources.values()}
            if source_node.as_sql_table_node is None:
                contents = self._name_step(source.contents, aliases_in_select)
                select_node = source_node.as_select_node
                select_columns = select_node.select_columns if select_node else ()
                # PostgreSQL stores a CTE with random values instead of merging it with the query, which is slower.
                is_deterministic = all(column.expr.is_deterministic for column in select_columns)
                if self._move_subqueries_to_ctes and is_deterministic:
                    self._ctes.append(SqlCteNode.create(source.node, cte_alias=contents.name))
                    new_source_node = SqlTableNode.create(SqlTable(schema_name=None, table_name=contents.name))
            else:
                # Aliases for a table only need to be unique in this SELECT, so that each query can call it `trips`.
                unavailable = unavailable_aliases | aliases_in_select
                names = [source.contents.name]
                # A second read of the same source is easier to recognize with a number.
                if source.contents.name.lower() not in aliases_in_select:
                    names.append(f"{source.contents.table_name}_table")
                alias_name = self._find_unused_name(names, unavailable | RESERVED_WORDS_AND_USER)
                contents = dataclasses.replace(source.contents, name=alias_name)
            sources[alias] = contents
            new_source_nodes.append(new_source_node)

        def rename(expr: SqlExpressionNode) -> SqlExpressionNode:
            return expr.rewrite(
                SqlColumnReplacements(
                    {
                        ref.col_ref: SqlColumnReferenceExpression.create(
                            SqlColumnReference(sources[ref.col_ref.table_alias].name, ref.col_ref.column_name),
                            should_render_table_alias=ref.should_render_table_alias,
                        )
                        for ref in expr.lineage.column_reference_exprs
                        if ref.col_ref.table_alias in sources
                    },
                    only_table_aliases=True,
                )
            )

        if self._move_subqueries_to_ctes:
            ctes = tuple(self._ctes) if is_outermost_select else ()
        self._cte_alias_to_contents = outer_cte_alias_to_contents

        aliases = tuple(contents.name for contents in sources.values())
        return _NamedNode(
            node=SqlSelectStatementNode.create(
                # The description would be above the CTEs, where it seems to be about all of the query.
                description="" if ctes else _clean_description(node.description),
                select_columns=tuple(dataclasses.replace(x, expr=rename(x.expr)) for x in node.select_columns),
                from_source=new_source_nodes[0],
                from_source_alias=aliases[0],
                cte_sources=ctes,
                join_descs=tuple(
                    dataclasses.replace(
                        join,
                        right_source=right_source,
                        right_source_alias=alias,
                        on_condition=rename(join.on_condition) if join.on_condition else None,
                    )
                    for join, right_source, alias in zip(node.join_descs, new_source_nodes[1:], aliases[1:])
                ),
                group_bys=tuple(dataclasses.replace(x, expr=rename(x.expr)) for x in node.group_bys),
                order_bys=tuple(dataclasses.replace(x, expr=rename(x.expr)) for x in node.order_bys),
                where=rename(node.where) if node.where else None,
                limit=node.limit,
                distinct=node.distinct,
            ),
            contents=_describe_select(node, sources),
        )


class SqlReadableNameOptimizer(SqlPlanOptimizer):
    """Names tables, subqueries and CTEs by what they hold, and removes comments that don't explain the SQL.

    This makes the SQL for a query always the same, as other names have numbers that depend on earlier queries.

    e.g. from

    -- Read From CTE For node_id=sma_10004
    SELECT subq_3.day, SUM(subq_3.__trips) AS trips
    FROM (
      SELECT trips_src_10000.day AS day, 1 AS __trips FROM demo.trips trips_src_10000
    ) subq_3
    GROUP BY subq_3.day

    to

    SELECT trips_rows.day, SUM(trips_rows.__trips) AS trips
    FROM (
      SELECT trips.day AS day, 1 AS __trips FROM demo.trips
    ) trips_rows
    GROUP BY trips_rows.day
    """

    def __init__(self, allow_cte: bool) -> None:
        """Initializer.

        Args:
            allow_cte: Whether to write a query with several subqueries as a list of CTEs, which reads from top to bottom.
        """
        self._allow_cte = allow_cte

    @override
    def optimize(self, node: SqlPlanNode) -> SqlPlanNode:
        selects = tuple(selects_in_query(node))
        # All CTEs get new names.
        cte_aliases = {cte.cte_alias for select in selects for cte in select.cte_sources}
        names = {name.lower() for name in _names_in_query(node, cte_aliases)}
        # A single subquery is short enough to read in place.
        move_subqueries_to_ctes = self._allow_cte and len(selects) > 2
        return node.accept(_ReadableNameVisitor(RESERVED_WORDS_AND_USER | names, move_subqueries_to_ctes)).node
