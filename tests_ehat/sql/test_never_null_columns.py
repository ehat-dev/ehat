"""Tests finding the columns of a SELECT that can't be NULL."""

from __future__ import annotations

import logging
from typing import Optional, Sequence

import pytest
from ehat_semantics.sql.sql_exprs import (
    SqlColumnReferenceExpression,
    SqlComparison,
    SqlComparisonExpression,
    SqlDateTruncExpression,
    SqlStringExpression,
)
from ehat_semantics.sql.sql_join_type import SqlJoinType
from ehat_semantics.sql.sql_table import SqlTable

from ehat.protocols.sql_client import SqlClient
from ehat.sql.never_null_columns import NeverNullColumnFinder
from ehat.sql.sql_cte_node import SqlCteNode
from ehat.sql.sql_plan import SqlPlan, SqlPlanNode, SqlSelectColumn
from ehat.sql.sql_select_node import SqlJoinDescription, SqlSelectStatementNode
from ehat.sql.sql_select_text_node import SqlSelectTextNode
from ehat.sql.sql_table_node import SqlTableNode
from ehat_semantic_interfaces.type_enums import TimeGranularity

logger = logging.getLogger(__name__)


def _column(table_alias: str, column_name: str) -> SqlSelectColumn:
    return SqlSelectColumn.from_column_reference(table_alias, column_name)


def _date_trunc(grain: TimeGranularity) -> SqlSelectColumn:
    return SqlSelectColumn(
        expr=SqlDateTruncExpression.create(
            time_granularity=grain, arg=SqlColumnReferenceExpression.from_column_reference("t", "started")
        ),
        column_alias=grain.value,
    )


def _select(
    source: SqlPlanNode,
    select_columns: Sequence[SqlSelectColumn],
    where: Optional[str] = None,
    source_alias: str = "t",
    join_descs: Sequence[SqlJoinDescription] = (),
    cte_sources: Sequence[SqlCteNode] = (),
) -> SqlSelectStatementNode:
    return SqlSelectStatementNode.create(
        description="test",
        select_columns=tuple(select_columns),
        from_source=source,
        from_source_alias=source_alias,
        join_descs=tuple(join_descs),
        where=SqlStringExpression.create(where) if where else None,
        cte_sources=tuple(cte_sources),
    )


def _trips(where: Optional[str] = None) -> SqlSelectStatementNode:
    """Trip 2 doesn't have a time, and no station. Trip 3 has a station that doesn't exist."""
    return _select(
        SqlSelectTextNode.create(
            "SELECT 1 AS id, CAST('2020-01-05' AS TIMESTAMP) AS started, 1 AS station_id "
            "UNION ALL SELECT 2, NULL, NULL UNION ALL SELECT 3, CAST('2020-02-05' AS TIMESTAMP), 3"
        ),
        (_column("t", "station_id"), _date_trunc(TimeGranularity.DAY), _date_trunc(TimeGranularity.MONTH)),
        where,
    )


def _trips_with_stations(
    join_type: SqlJoinType, where: Optional[str] = None, trips_where: Optional[str] = None
) -> SqlSelectStatementNode:
    """Station 4 has no trips."""
    return _select(
        _trips(trips_where),
        (_column("trips", "month"), _column("trips", "station_id"), _column("stations", "id")),
        where,
        source_alias="trips",
        join_descs=(
            SqlJoinDescription(
                right_source=SqlSelectTextNode.create("SELECT 1 AS id UNION ALL SELECT 4"),
                right_source_alias="stations",
                join_type=join_type,
                on_condition=SqlComparisonExpression.create(
                    left_expr=SqlColumnReferenceExpression.from_column_reference("trips", "station_id"),
                    comparison=SqlComparison.EQUALS,
                    right_expr=SqlColumnReferenceExpression.from_column_reference("stations", "id"),
                ),
            ),
        ),
    )


_DAY_FILTER = "t.started >= '2020-01-01'"


@pytest.mark.parametrize(
    "select_node, expected_columns",
    (
        (_trips(), ()),
        (_trips(_DAY_FILTER), ("day", "month")),
        (_trips("t.station_id = 1"), ("station_id",)),
        (_trips(f"{_DAY_FILTER} OR t.id = 2"), ()),
        # The filter is in a later step, and it's for another grain.
        (_select(_trips(), (_column("s", "month"),), "day >= '2020-01-01'", source_alias="s"), ("month",)),
        (_trips_with_stations(SqlJoinType.INNER), ("station_id", "id")),
        (_trips_with_stations(SqlJoinType.INNER, trips_where=_DAY_FILTER), ("month", "station_id", "id")),
        (_trips_with_stations(SqlJoinType.LEFT_OUTER), ()),
        (_trips_with_stations(SqlJoinType.LEFT_OUTER, trips_where=_DAY_FILTER), ("month",)),
        (_trips_with_stations(SqlJoinType.LEFT_OUTER, where="stations.id = 1"), ("id",)),
        # A station without trips doesn't have a month.
        (_trips_with_stations(SqlJoinType.FULL_OUTER, trips_where=_DAY_FILTER), ()),
        (_trips_with_stations(SqlJoinType.FULL_OUTER, where="trips.day >= '2020-01-01'"), ("month",)),
    ),
)
def test_never_null_columns(
    sql_client: SqlClient, select_node: SqlSelectStatementNode, expected_columns: Sequence[str]
) -> None:
    """Check which columns are found, and that the database doesn't return a NULL for them."""
    _check(sql_client, select_node, expected_columns, cte_nodes=())


def test_never_null_columns_of_cte(sql_client: SqlClient) -> None:
    """A filter in a CTE counts as well."""
    cte_node = SqlCteNode.create(_trips(_DAY_FILTER), cte_alias="filtered_trips")
    select_node = _select(
        SqlTableNode.create(SqlTable(schema_name=None, table_name="filtered_trips")),
        (_column("t", "month"), _column("t", "station_id")),
        cte_sources=(cte_node,),
    )
    _check(sql_client, select_node, ("month",), cte_nodes=(cte_node,))


def _check(
    sql_client: SqlClient,
    select_node: SqlSelectStatementNode,
    expected_columns: Sequence[str],
    cte_nodes: Sequence[SqlCteNode],
) -> None:
    finder = NeverNullColumnFinder(cte_nodes)
    column_names = tuple(column.column_alias for column in select_node.select_columns)
    found_columns = tuple(name for name in column_names if finder.are_never_null(select_node, (name,)))
    if found_columns != tuple(expected_columns):
        pytest.fail(f"Expected {expected_columns}, got {found_columns}")

    data_table = sql_client.query(sql_client.sql_plan_renderer.render_sql_plan(SqlPlan(select_node)).sql)
    if not data_table.rows:
        pytest.fail("The query doesn't return any rows, so this doesn't test anything")
    for name in found_columns:
        if any(row[column_names.index(name)] is None for row in data_table.rows):
            pytest.fail(f"{name} is NULL in {data_table.rows}")
