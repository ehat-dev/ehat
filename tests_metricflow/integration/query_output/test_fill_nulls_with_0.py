from __future__ import annotations

import copy
import datetime
import logging

import pytest
from _pytest.fixtures import FixtureRequest
from metricflow_semantics.errors.error_classes import UnableToSatisfyQueryError
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from metricflow_semantics.specs.query_param_implementations import (
    DimensionOrEntityParameter,
    OrderByParameter,
    TimeDimensionParameter,
)
from metricflow_semantics.test_helpers.config_helpers import MetricFlowTestConfiguration

from metricflow.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
from metricflow.protocols.sql_client import SqlClient, SqlEngine
from metricflow_semantic_interfaces.implementations.filters.where_filter import (
    PydanticWhereFilter,
    PydanticWhereFilterIntersection,
)
from metricflow_semantic_interfaces.implementations.metric import (
    PydanticCumulativeTypeParams,
    PydanticMetric,
    PydanticMetricInput,
    PydanticMetricTypeParams,
)
from metricflow_semantic_interfaces.implementations.node_relation import PydanticNodeRelation
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from metricflow_semantic_interfaces.implementations.time_spine import PydanticTimeSpine, PydanticTimeSpinePrimaryColumn
from metricflow_semantic_interfaces.type_enums import TimeGranularity
from metricflow_semantic_interfaces.type_enums.date_part import DatePart
from metricflow_semantic_interfaces.type_enums.metric_type import MetricType
from tests_metricflow.integration.conftest import IntegrationTestHelpers
from tests_metricflow.snapshot_utils import assert_str_snapshot_equal

logger = logging.getLogger(__name__)


@pytest.mark.sql_engine_snapshot
def test_simple_fill_nulls_with_0_metric_time(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_fill_nulls_with_0"],
            group_by_names=["metric_time"],
            order_by_names=["metric_time"],
            time_constraint_start=datetime.datetime(2019, 11, 27),
            time_constraint_end=datetime.datetime(2020, 1, 5),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_simple_fill_nulls_with_0_month(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_fill_nulls_with_0"],
            group_by_names=["metric_time__month"],
            order_by_names=["metric_time__month"],
            time_constraint_start=datetime.datetime(2019, 1, 1),
            time_constraint_end=datetime.datetime(2020, 12, 1),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_simple_join_to_time_spine(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_join_to_time_spine"],
            group_by_names=["metric_time"],
            time_constraint_start=datetime.datetime(2019, 11, 27),
            time_constraint_end=datetime.datetime(2020, 1, 5),
            order_by_names=["metric_time"],
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_fill_nulls_with_0_multi_metric_query(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_fill_nulls_with_0", "views"],
            group_by_names=["metric_time"],
            order_by_names=["metric_time"],
            time_constraint_start=datetime.datetime(2019, 11, 27),
            time_constraint_end=datetime.datetime(2020, 1, 5),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_fill_nulls_with_0_multi_metric_query_with_categorical_dimension(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_fill_nulls_with_0_without_time_spine", "views"],
            group_by_names=["metric_time", "listing__is_lux_latest"],
            order_by_names=["metric_time", "listing__is_lux_latest"],
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_join_to_time_spine_with_filter_not_in_group_by(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    if sql_client.sql_engine_type is SqlEngine.TRINO:
        pytest.skip(
            "Trino does not support the syntax used in this where filter, but it can't be made engine-agnostic."
        )

    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_join_to_time_spine_with_tiered_filters"],
            group_by_names=["metric_time__day"],
            order_by_names=["metric_time__day"],
            where_constraints=["{{ TimeDimension('metric_time', 'month') }} = '2020-01-01'"],
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_join_to_time_spine_with_filter_smaller_than_group_by(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    if sql_client.sql_engine_type is SqlEngine.TRINO:
        pytest.skip(
            "Trino does not support the syntax used in this where filter, but it can't be made engine-agnostic."
        )

    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["archived_users_join_to_time_spine"],
            group_by_names=["metric_time__day"],
            order_by_names=["metric_time__day"],
            where_constraints=[
                "{{ TimeDimension('metric_time', 'hour') }} >= '2020-01-01 00:09:00'",
                "{{ TimeDimension('metric_time', 'day') }} = '2020-01-01'",
            ],
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_join_to_time_spine_with_filter_not_in_group_by_using_agg_time(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    if sql_client.sql_engine_type is SqlEngine.TRINO:
        pytest.skip(
            "Trino does not support the syntax used in this where filter, but it can't be made engine-agnostic."
        )

    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_join_to_time_spine_with_tiered_filters"],
            group_by_names=["booking__ds__day"],
            order_by_names=["booking__ds__day"],
            where_constraints=["{{ TimeDimension('booking__ds', 'month') }} = '2020-01-01'"],
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_join_to_time_spine_with_filter_not_in_group_by_using_agg_time_and_metric_time(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    if sql_client.sql_engine_type is SqlEngine.TRINO:
        pytest.skip(
            "Trino does not support the syntax used in this where filter, but it can't be made engine-agnostic."
        )

    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_join_to_time_spine_with_tiered_filters"],
            group_by_names=["metric_time__day"],
            order_by_names=["metric_time__day"],
            where_constraints=["{{ TimeDimension('booking__ds', 'month') }} = '2020-01-01'"],
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_join_to_time_spine_with_custom_grain_in_group_by(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_join_to_time_spine"],
            group_by_names=["booking__ds__alien_day"],
            order_by_names=["booking__ds__alien_day"],
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_join_to_timespine_metric_with_custom_granularity_filter(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    if sql_client.sql_engine_type is SqlEngine.TRINO:
        pytest.skip(
            "Trino does not support the syntax used in this where filter, but it can't be made engine-agnostic."
        )

    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("bookings_join_to_time_spine",),
            group_by_names=("metric_time__alien_day",),
            order_by_names=("metric_time__alien_day",),
            where_constraints=["{{ TimeDimension('metric_time', 'alien_day') }} = '2020-01-02'"],
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_join_to_timespine_metric_with_custom_granularity_filter_not_in_group_by(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    if sql_client.sql_engine_type is SqlEngine.TRINO:
        pytest.skip(
            "Trino does not support the syntax used in this where filter, but it can't be made engine-agnostic."
        )

    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("bookings_join_to_time_spine",),
            group_by_names=("metric_time__day",),
            order_by_names=("metric_time__day",),
            where_constraints=[
                "{{ TimeDimension('metric_time', 'alien_day') }} = '2020-01-02'",
                "{{ TimeDimension('metric_time', 'year') }} = '2019-01-01'",
            ],
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.duckdb_only
@pytest.mark.sql_engine_snapshot
def test_join_to_timespine_metric_with_date_part(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Test join_to_timespine metric with date part."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("bookings_join_to_time_spine",),
            group_by=(TimeDimensionParameter(name="metric_time", date_part=DatePart.MONTH),),
            order_by=(OrderByParameter(order_by=TimeDimensionParameter(name="metric_time", date_part=DatePart.MONTH)),),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    "metric, expected",
    [
        ("every_two_days_bookers_fill_nulls_with_0", 0),
        ("rolling_bookings", 0),
        ("rolling_bookings", 7),
        ("every_two_days_bookers", None),
    ],
)
def test_combined_cumulative_fill(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    metric: str,
    expected: int | None,
) -> None:
    """Views without bookings retain the fill of a legacy measure or a native simple metric input."""
    manifest = simple_semantic_manifest.copy(deep=True)
    bookings = next(item for item in manifest.metrics if item.name == "bookings")
    bookings.type_params.fill_nulls_with = expected
    manifest.metrics.append(
        PydanticMetric.parse_obj(
            {
                "name": "rolling_bookings",
                "type": "cumulative",
                "type_params": {
                    "cumulative_type_params": {
                        "metric": {"name": "bookings"},
                        "window": {"count": 2, "granularity": "day"},
                    }
                },
            }
        )
    )
    engine = MetricFlowEngine(
        semantic_manifest_lookup=SemanticManifestLookup(manifest), sql_client=it_helpers.sql_client
    )
    result = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=[metric, "views"],
            group_by_names=["metric_time__day", "listing"],
            time_constraint_start=datetime.datetime(2020, 1, 2),
            time_constraint_end=datetime.datetime(2020, 1, 2),
        )
    ).result_df
    assert result is not None
    listing_index = result.column_name_index("listing")
    metric_index = result.column_name_index(metric)
    assert [row[metric_index] for row in result.rows if row[listing_index] == "l7891283-incomplete"] == [expected]


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    "optimizations",
    [DataflowPlanOptimization.enabled_optimizations(), DataflowPlanOptimization.all_optimizations()],
    ids=["depth_first", "pass_through"],
)
def test_filled_calendar_mixed_filter(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization]
) -> None:
    """Filtering on a hidden month and a grouped dimension should give the same first two days either way."""
    january = "{{ TimeDimension('metric_time', 'month') }} = '2020-01-01'"
    instant = "{{ Dimension('booking__is_instant') }}"
    expected = it_helpers.sql_client.query(
        f"""SELECT ds, is_instant, COUNT(*), COUNT(DISTINCT guest_id)
        FROM {it_helpers.source_schema}.fct_bookings
        WHERE ds >= '2020-01-01' AND ds < '2020-02-01' AND is_instant
        GROUP BY ds, is_instant ORDER BY ds LIMIT 2"""
    )
    for filters in ((f"{january} AND {instant}",), (january, instant)):
        result = it_helpers.mf_engine.query(
            MetricFlowQueryRequest.create(
                metric_names=("bookings_fill_nulls_with_0", "bookers"),
                group_by_names=("metric_time__day", "booking__is_instant"),
                order_by_names=("metric_time__day",),
                where_constraints=filters,
                dataflow_plan_optimizations=optimizations,
                limit=2,
            )
        ).result_df
        if result is None or result.rows != expected.rows or expected.row_count != 2:
            pytest.fail(f"Expected {expected.rows}, got {result}")


@pytest.mark.duckdb_only
def test_filled_calendar_mixed_date_part(it_helpers: IntegrationTestHelpers) -> None:
    """Keep December facts and January gaps, but exclude December gaps."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("bookings_fill_nulls_with_0",),
            group_by_names=("metric_time__day", "booking__is_instant"),
            order_by_names=("metric_time__day",),
            time_constraint_start=datetime.datetime(2019, 12, 19),
            time_constraint_end=datetime.datetime(2020, 1, 4),
            where_constraints=(
                "{{ Dimension('booking__is_instant') }} OR "
                "({{ TimeDimension('metric_time', date_part_name='month') }} = 1 "
                "AND {{ Dimension('booking__is_instant') }} IS NULL)",
            ),
        )
    ).result_df
    expected = (
        (datetime.datetime(2019, 12, 19), True, 6),
        (datetime.datetime(2020, 1, 1), True, 3),
        (datetime.datetime(2020, 1, 2), True, 3),
        (datetime.datetime(2020, 1, 3), None, 0),
        (datetime.datetime(2020, 1, 4), None, 0),
    )
    if result is None or result.rows != expected:
        pytest.fail(f"Expected {expected}, got {result}")


def test_filled_calendar_mixed_hidden_dimension(it_helpers: IntegrationTestHelpers) -> None:
    """An ungrouped dimension is unavailable when evaluating a mixed filter on a new calendar row."""
    with pytest.raises(UnableToSatisfyQueryError, match="separate filters"):
        it_helpers.mf_engine.explain(
            MetricFlowQueryRequest.create(
                metric_names=("bookings_join_to_time_spine",),
                group_by_names=("metric_time__day",),
                where_constraints=(
                    "{{ TimeDimension('metric_time', 'month') }} = '2020-01-01' "
                    "AND {{ Dimension('booking__is_instant') }}",
                ),
            )
        )


@pytest.mark.duckdb_only
def test_filled_calendar_mixed_finer_grain(it_helpers: IntegrationTestHelpers) -> None:
    """Two matching days should contribute to one monthly group for both filled metrics."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("bookings_fill_nulls_with_0", "bookings_join_to_time_spine"),
            group_by_names=("metric_time__month", "booking__is_instant"),
            where_constraints=(
                "{{ TimeDimension('metric_time', 'day') }} BETWEEN '2020-01-01' AND '2020-01-02' "
                "AND {{ Dimension('booking__is_instant') }}",
            ),
        )
    ).result_df
    expected = ((datetime.datetime(2020, 1, 1), True, 6, 6),)
    if result is None or result.rows != expected:
        pytest.fail(f"Expected {expected}, got {result}")


@pytest.fixture
def manifest_with_weekly_spine(
    it_helpers: IntegrationTestHelpers, simple_semantic_manifest: PydanticSemanticManifest
) -> PydanticSemanticManifest:
    """Provide both calendar sources so the planner has to choose between them."""
    manifest = copy.deepcopy(simple_semantic_manifest)
    weekly = PydanticNodeRelation(schema_name=it_helpers.source_schema, alias="weekly_spine")
    it_helpers.sql_client.execute(
        f"CREATE VIEW IF NOT EXISTS {weekly.relation_name} AS "
        f"SELECT DISTINCT DATE_TRUNC('week', ds) AS ds FROM {it_helpers.source_schema}.mf_time_spine"
    )
    manifest.project_configuration.time_spines.append(
        PydanticTimeSpine(
            node_relation=weekly,
            primary_column=PydanticTimeSpinePrimaryColumn(name="ds", time_granularity=TimeGranularity.WEEK),
        )
    )
    return manifest


@pytest.mark.duckdb_only
def test_filled_calendar_weekly_facts(
    it_helpers: IntegrationTestHelpers, manifest_with_weekly_spine: PydanticSemanticManifest
) -> None:
    """Weekly facts belong only to the month containing the week start."""
    bookings = next(model for model in manifest_with_weekly_spine.semantic_models if model.name == "bookings_source")
    date = next(dimension for dimension in bookings.dimensions if dimension.name == "ds")
    if date.type_params is None:
        pytest.fail("Expected the booking date to have a grain.")
    date.expr = "DATE_TRUNC('week', ds)"
    date.type_params.time_granularity = TimeGranularity.WEEK
    engine = MetricFlowEngine(
        semantic_manifest_lookup=SemanticManifestLookup(manifest_with_weekly_spine), sql_client=it_helpers.sql_client
    )
    result = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("bookings_fill_nulls_with_0",),
            group_by_names=("metric_time__week", "metric_time__month"),
            time_constraint_start=datetime.datetime(2019, 12, 30),
            time_constraint_end=datetime.datetime(2020, 1, 5),
        )
    ).result_df
    expected = ((datetime.datetime(2019, 12, 30), datetime.datetime(2019, 12, 1), 15),)
    if result is None or result.rows != expected:
        pytest.fail(f"Expected {expected}, got {result}")


@pytest.mark.duckdb_only
@pytest.mark.parametrize("group_by", ["metric_time__month", "booking__ds__month"])
@pytest.mark.parametrize("combined", [True, False])
def test_filled_calendar_week_crossing_year(
    it_helpers: IntegrationTestHelpers,
    manifest_with_weekly_spine: PydanticSemanticManifest,
    group_by: str,
    combined: bool,
) -> None:
    """A weekly spine cannot distinguish the December and January portions of the same week."""
    engine = MetricFlowEngine(
        semantic_manifest_lookup=SemanticManifestLookup(manifest_with_weekly_spine), sql_client=it_helpers.sql_client
    )
    week = "{{ TimeDimension('metric_time', 'week') }} = '2019-12-30'"
    instant = "{{ Dimension('booking__is_instant') }}"
    result = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("bookings_join_to_time_spine",),
            group_by_names=(group_by, "booking__is_instant"),
            time_constraint_start=datetime.datetime(2020, 1, 1),
            time_constraint_end=datetime.datetime(2020, 1, 31),
            where_constraints=(f"{week} AND {instant}",) if combined else (week, instant),
        )
    ).result_df
    expected = ((datetime.datetime(2020, 1, 1), True, 6),)
    if result is None or result.rows != expected:
        pytest.fail(f"Expected {expected}, got {result}")


@pytest.mark.duckdb_only
def test_filled_calendar_partial_month(it_helpers: IntegrationTestHelpers) -> None:
    """A hidden year must not remove a partial month of empty days."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("bookings_fill_nulls_with_0",),
            group_by=(
                TimeDimensionParameter(name="metric_time", date_part=DatePart.MONTH),
                DimensionOrEntityParameter(name="booking__is_instant"),
            ),
            time_constraint_start=datetime.datetime(2020, 1, 15),
            time_constraint_end=datetime.datetime(2020, 1, 20),
            where_constraints=(
                "{{ TimeDimension('metric_time', 'year') }} = '2020-01-01' AND {{ Dimension('booking__is_instant') }} IS NULL",
            ),
        )
    ).result_df
    if result is None or result.rows != ((1, None, 0),):
        pytest.fail(f"Expected one January gap, got {result}")


@pytest.mark.duckdb_only
def test_filled_calendar_split_week(it_helpers: IntegrationTestHelpers) -> None:
    """Only the January portion of this week has matching facts."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("bookings_join_to_time_spine",),
            group_by_names=("metric_time__week", "metric_time__month", "booking__is_instant"),
            where_constraints=(
                "{{ TimeDimension('metric_time', 'day') }} BETWEEN '2019-12-30' AND '2020-01-05' "
                "AND {{ Dimension('booking__is_instant') }}",
            ),
        )
    ).result_df
    expected = ((datetime.datetime(2019, 12, 30), datetime.datetime(2020, 1, 1), True, 6),)
    if result is None or result.rows != expected:
        pytest.fail(f"Expected {expected}, got {result}")


@pytest.mark.duckdb_only
def test_filled_calendar_input_filter(
    it_helpers: IntegrationTestHelpers, simple_semantic_manifest: PydanticSemanticManifest
) -> None:
    """Derived input and cumulative definition filters constrain facts without removing gaps."""
    manifest = copy.deepcopy(simple_semantic_manifest)
    predicate = PydanticWhereFilter(
        where_sql_template="{{ TimeDimension('metric_time', 'month') }} = '2020-01-01' AND {{ Dimension('booking__is_instant') }}"
    )
    filters = PydanticWhereFilterIntersection(where_filters=[predicate])
    source = PydanticMetricInput(name="bookings_fill_nulls_with_0", filter=filters)
    manifest.metrics.append(
        PydanticMetric(
            name="filtered_bookings",
            type=MetricType.DERIVED,
            type_params=PydanticMetricTypeParams(metrics=[source], expr=source.name),
        )
    )
    manifest.metrics.append(
        PydanticMetric(
            name="running_filtered_bookings",
            type=MetricType.CUMULATIVE,
            type_params=PydanticMetricTypeParams(
                cumulative_type_params=PydanticCumulativeTypeParams(metric=PydanticMetricInput(name=source.name))
            ),
            filter=filters,
        )
    )
    engine = MetricFlowEngine(
        semantic_manifest_lookup=SemanticManifestLookup(manifest), sql_client=it_helpers.sql_client
    )
    result = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("filtered_bookings", "running_filtered_bookings"),
            group_by_names=("metric_time__day",),
            order_by_names=("metric_time__day",),
            time_constraint_start=datetime.datetime(2020, 1, 1),
            time_constraint_end=datetime.datetime(2020, 1, 3),
        )
    ).result_df
    expected = (
        (datetime.datetime(2020, 1, 1), 3, 15),
        (datetime.datetime(2020, 1, 2), 3, 18),
        (datetime.datetime(2020, 1, 3), 0, 18),
    )
    if result is None or result.rows != expected:
        pytest.fail(f"Expected {expected}, got {result}")


@pytest.mark.duckdb_only
@pytest.mark.parametrize("combined", [True, False])
def test_filled_calendar_grouped_input_filter(
    it_helpers: IntegrationTestHelpers, simple_semantic_manifest: PydanticSemanticManifest, combined: bool
) -> None:
    """A filled row must still match an input filter when the query groups by all its operands."""
    manifest = copy.deepcopy(simple_semantic_manifest)
    day = "{{ TimeDimension('metric_time', 'day') }} >= '2020-01-01'"
    instant = "{{ Dimension('booking__is_instant') }}"
    filters = (f"{day} AND {instant}",) if combined else (day, instant)
    source = PydanticMetricInput(
        name="bookings_fill_nulls_with_0",
        filter=PydanticWhereFilterIntersection(
            where_filters=[PydanticWhereFilter(where_sql_template=predicate) for predicate in filters]
        ),
    )
    manifest.metrics.append(
        PydanticMetric(
            name="filtered_instant_bookings",
            type=MetricType.DERIVED,
            type_params=PydanticMetricTypeParams(metrics=[source], expr=source.name),
        )
    )
    engine = MetricFlowEngine(
        semantic_manifest_lookup=SemanticManifestLookup(manifest), sql_client=it_helpers.sql_client
    )
    result = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("filtered_instant_bookings",),
            group_by_names=("metric_time__day", "booking__is_instant"),
            order_by_names=("metric_time__day",),
            time_constraint_start=datetime.datetime(2019, 12, 31),
            time_constraint_end=datetime.datetime(2020, 1, 3),
        )
    ).result_df
    expected = it_helpers.sql_client.query(
        f"""SELECT ds, is_instant, COUNT(*) FROM {it_helpers.source_schema}.fct_bookings
        WHERE ds BETWEEN '2020-01-01' AND '2020-01-03' AND is_instant
        GROUP BY ds, is_instant ORDER BY ds"""
    )
    if result is None or result.rows != expected.rows or expected.row_count != 2:
        pytest.fail(f"Expected {expected.rows}, got {result}")


@pytest.mark.duckdb_only
def test_filled_calendar_offset_dimension_filter(it_helpers: IntegrationTestHelpers) -> None:
    """A shifted input must also exclude filled rows with a NULL grouped dimension."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("bookings_growth_2_weeks_fill_nulls_with_0",),
            group_by_names=("metric_time__day", "booking__is_instant"),
            order_by_names=("metric_time__day",),
            where_constraints=("{{ Dimension('booking__is_instant') }}",),
            time_constraint_start=datetime.datetime(2020, 1, 1),
            time_constraint_end=datetime.datetime(2020, 1, 5),
        )
    ).result_df
    expected = ((datetime.datetime(2020, 1, 1), True, -3), (datetime.datetime(2020, 1, 2), True, -3))
    if result is None or result.rows != expected:
        pytest.fail(f"Expected {expected}, got {result}")
