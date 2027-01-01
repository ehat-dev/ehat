"""Filters are written once if all metrics of a query share them, without changing the rows."""

from __future__ import annotations

import datetime
import logging
from typing import Callable, FrozenSet, Optional, Tuple

import pytest
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from ehat_semantics.sql.sql_exprs import (
    SqlAggregateFunctionExpression,
    SqlBetweenExpression,
    SqlColumnReference,
    SqlColumnReferenceExpression,
    SqlComparison,
    SqlComparisonExpression,
    SqlExpressionNode,
    SqlFunction,
    SqlIntegerExpression,
    SqlStringExpression,
    SqlStringLiteralExpression,
)
from ehat_semantics.sql.sql_join_type import SqlJoinType
from ehat_semantics.sql.sql_table import SqlTable

from ehat.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from ehat.protocols.sql_client import SqlEngine
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from ehat.sql.optimizer.rewriting_sub_query_reducer import SqlRewritingSubQueryReducer
from ehat.sql.sql_plan import SqlPlan, SqlSelectColumn
from ehat.sql.sql_select_node import SqlJoinDescription, SqlSelectStatementNode
from ehat.sql.sql_table_node import SqlTableNode
from ehat_semantic_interfaces.implementations.filters.where_filter import (
    PydanticWhereFilter,
    PydanticWhereFilterIntersection,
)
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from tests_ehat.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)

_COUNTRY = "{{ Dimension('listing__country_latest') }}"
_IS_INSTANT = "{{ Dimension('booking__is_instant') }}"


@pytest.mark.parametrize(
    "metric_names, group_by_names, where, expected_counts",
    (
        # The filter of the first metric is also the filter of the query, so both metrics have the same rows.
        (("instant_booking_value", "booking_value"), ("listing",), _IS_INSTANT, (0, 0)),
        (("instant_booking_value", "referred_bookings"), ("listing",), _IS_INSTANT, (0, 0)),
        # One metric has another filter.
        (("instant_booking_value", "booking_value"), ("listing",), f"{_COUNTRY} = 'us'", (1, 0)),
        (("instant_booking_value", "booking_value"), (), f"{_COUNTRY} = 'us'", (1, 0)),
        # No rows, which has to give NULL.
        (("instant_booking_value", "booking_value"), (), f"{_COUNTRY} = 'nowhere'", (1, 0)),
        # Both metrics have another filter. One listing has rows for neither of them, so it must not be in the result.
        (
            ("instant_booking_value", "booking_value_for_non_null_listing_id"),
            ("listing",),
            f"{_COUNTRY} = 'us'",
            (2, 1),
        ),
    ),
)
def test_shared_filter_is_written_once(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    metric_names: Tuple[str, ...],
    group_by_names: Tuple[str, ...],
    where: str,
    expected_counts: Tuple[int, int],
) -> None:
    """`CASE` and `OR` only have the filters that aren't shared. `expected_counts` are the numbers of `CASE` and `OR`."""
    manifest = simple_semantic_manifest.copy(deep=True)
    metric = next(metric for metric in manifest.metrics if metric.name == "booking_value_for_non_null_listing_id")
    metric.filter = PydanticWhereFilterIntersection(
        where_filters=[PydanticWhereFilter(where_sql_template="{{ Entity('listing') }} = 'l5948301'")]
    )
    engine = EhatEngine(semantic_manifest_lookup=SemanticManifestLookup(manifest), sql_client=it_helpers.sql_client)
    results = []
    sql = ""
    # Without optimizers, each metric has its own subquery with a WHERE.
    optimizations: Tuple[Tuple[Optional[FrozenSet[DataflowPlanOptimization]], SqlOptimizationLevel], ...] = (
        (frozenset(), SqlOptimizationLevel.O0),
        (None, SqlOptimizationLevel.O5),
    )
    for dataflow_optimizations, level in optimizations:
        request = EhatQueryRequest.create(
            metric_names=metric_names,
            group_by_names=group_by_names,
            where_constraints=(where,),
            dataflow_plan_optimizations=dataflow_optimizations,
            sql_optimization_level=level,
        )
        result = engine.query(request)
        if result.result_df is None:
            pytest.fail("No result")
        results.append(sorted(result.result_df.rows, key=str))
        sql = result.sql
    # Databases can add up values in another order, which changes the last digits.
    if not results[0] or results[0] != [pytest.approx(row) for row in results[1]]:
        pytest.fail(f"Expected {results[0]}, got {results[1]} from:\n{sql}")

    # ClickHouse has a subquery for each filter if there is no GROUP BY.
    if it_helpers.sql_client.sql_engine_type is SqlEngine.CLICKHOUSE and not group_by_names:
        return
    counts = (sql.count("CASE"), sql.count(" OR "))
    if counts != expected_counts:
        pytest.fail(f"Expected {expected_counts} CASE and OR, got {counts} in:\n{sql}")
    if "referred_bookings" in metric_names and "COUNT(" not in sql:
        pytest.fail(f"Expected a COUNT in:\n{sql}")


def _column(table_alias: str, column_name: str) -> SqlColumnReferenceExpression:
    return SqlColumnReferenceExpression.create(SqlColumnReference(table_alias, column_name))


def _first_day(table_alias: str) -> SqlBetweenExpression:
    day = SqlStringLiteralExpression.create("2020-01-01")
    return SqlBetweenExpression.create(_column(table_alias, "created_at"), day, day)


def _random(table_alias: str) -> SqlStringExpression:
    return SqlStringExpression.create(
        sql_expr="created_at IS NOT NULL AND RANDOM() IS NOT NULL",
        text_around_columns=("", " IS NOT NULL AND RANDOM() IS NOT NULL"),
        columns=(_column(table_alias, "created_at"),),
    )


@pytest.mark.parametrize(
    "join_type, filtered_alias, create_filter, filter_text, expected_count",
    (
        (SqlJoinType.INNER, "src", _first_day, "BETWEEN", 1),
        (SqlJoinType.LEFT_OUTER, "src", _first_day, "BETWEEN", 1),
        # Listings that aren't in `src` have a NULL date, so the second filter removes them.
        (SqlJoinType.FULL_OUTER, "src", _first_day, "BETWEEN", 2),
        # The table in the join has the alias of the table in `src`, but its dates aren't filtered yet.
        (SqlJoinType.LEFT_OUTER, "t", _first_day, "BETWEEN", 2),
        # Each evaluation can give another value.
        (SqlJoinType.LEFT_OUTER, "src", _random, "RANDOM()", 2),
    ),
)
def test_repeated_range_is_removed(
    it_helpers: IntegrationTestHelpers,
    join_type: SqlJoinType,
    filtered_alias: str,
    create_filter: Callable[[str], SqlExpressionNode],
    filter_text: str,
    expected_count: int,
) -> None:
    """A range is removed if the source of the rows already has it, e.g. for a calendar that is filtered before a join."""
    if create_filter is _random and it_helpers.sql_client.sql_engine_type in (SqlEngine.BIGQUERY, SqlEngine.CLICKHOUSE):
        pytest.skip("The engine doesn't have RANDOM()")

    listings = SqlTableNode.create(SqlTable(it_helpers.source_schema, "dim_listings_latest"))
    column_names = ("created_at", "user_id")
    source = SqlSelectStatementNode.create(
        description="Source",
        select_columns=tuple(SqlSelectColumn(_column("t", name), name) for name in column_names),
        from_source=listings,
        from_source_alias="t",
        where=create_filter("t"),
    )
    join = SqlSelectStatementNode.create(
        description="Join",
        select_columns=(
            SqlSelectColumn(_column(filtered_alias, "created_at"), "created_at"),
            SqlSelectColumn(_column("t", "listing_id"), "listing_id"),
        ),
        from_source=source,
        from_source_alias="src",
        join_descs=(
            SqlJoinDescription(
                right_source=listings,
                right_source_alias="t",
                on_condition=SqlComparisonExpression.create(
                    _column("src", "user_id"), SqlComparison.EQUALS, _column("t", "user_id")
                ),
                join_type=join_type,
            ),
        ),
    )
    node = SqlSelectStatementNode.create(
        description="Filter",
        select_columns=tuple(
            SqlSelectColumn(_column("outer_src", name), name) for name in ("created_at", "listing_id")
        ),
        from_source=join,
        from_source_alias="outer_src",
        where=create_filter("outer_src"),
    )
    render = it_helpers.sql_client.sql_plan_renderer.render_sql_plan
    sql = render(SqlPlan(SqlRewritingSubQueryReducer().optimize(node))).sql
    expected = it_helpers.sql_client.query(render(SqlPlan(node)).sql).rows
    actual = it_helpers.sql_client.query(sql).rows
    if not expected or sorted(actual, key=str) != sorted(expected, key=str):
        pytest.fail(f"Expected {expected}, got {actual} from:\n{sql}")
    if sql.count(filter_text) != expected_count:
        pytest.fail(f"Expected {expected_count} times {filter_text} in:\n{sql}")


def test_repeated_filter_without_columns_is_kept(it_helpers: IntegrationTestHelpers) -> None:
    """The subquery has a row with a count of 0, which the second `1 = 0` removes."""
    listings = SqlTableNode.create(SqlTable(it_helpers.source_schema, "dim_listings_latest"))
    never = SqlComparisonExpression.create(
        SqlIntegerExpression.create(1), SqlComparison.EQUALS, SqlIntegerExpression.create(0)
    )
    count = SqlAggregateFunctionExpression.create(SqlFunction.COUNT, (_column("t", "listing_id"),))
    join = SqlSelectStatementNode.create(
        description="Join",
        select_columns=(SqlSelectColumn(_column("src", "listings"), "listings"),),
        from_source=SqlSelectStatementNode.create(
            description="Count",
            select_columns=(SqlSelectColumn(count, "listings"),),
            from_source=listings,
            from_source_alias="t",
            where=never,
        ),
        from_source_alias="src",
        join_descs=(SqlJoinDescription(listings, "other_listings", SqlJoinType.CROSS_JOIN),),
        where=never,
    )
    node = SqlSelectStatementNode.create(
        description="Outer",
        select_columns=(SqlSelectColumn(_column("join_src", "listings"), "listings"),),
        from_source=join,
        from_source_alias="join_src",
    )
    sql = it_helpers.sql_client.sql_plan_renderer.render_sql_plan(
        SqlPlan(SqlRewritingSubQueryReducer().optimize(node))
    ).sql
    rows = it_helpers.sql_client.query(sql).rows
    if rows:
        pytest.fail(f"Expected no rows, got {rows} from:\n{sql}")


@pytest.mark.parametrize("where", ("1 = 1", "CAST({{ Dimension('booking__is_instant') }} AS VARCHAR) <> '\\'"))
def test_date_range_and_filter_without_known_columns(it_helpers: IntegrationTestHelpers, where: str) -> None:
    """Columns in some filters can't be replaced. The optimizer has to leave those as they are instead of failing."""
    request = EhatQueryRequest.create(
        metric_names=("booking_value",),
        group_by_names=("metric_time__day",),
        where_constraints=(where,),
        time_constraint_start=datetime.datetime(2020, 1, 1),
        time_constraint_end=datetime.datetime(2020, 1, 5),
    )
    sql = it_helpers.ehat_engine.explain(request).sql_statement.sql
    # If an optimizer fails, the SQL comes from a lower level, which has these names.
    if "subq_" in sql:
        pytest.fail(f"Expected optimized SQL, got:\n{sql}")
