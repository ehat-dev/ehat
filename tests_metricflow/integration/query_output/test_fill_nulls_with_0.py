from __future__ import annotations

import datetime
import logging

import pytest
from _pytest.fixtures import FixtureRequest
from metricflow_semantics.errors.error_classes import UnableToSatisfyQueryError
from metricflow_semantics.specs.query_param_implementations import OrderByParameter, TimeDimensionParameter
from metricflow_semantics.test_helpers.config_helpers import MetricFlowTestConfiguration

from metricflow.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from metricflow.engine.metricflow_engine import MetricFlowQueryRequest
from metricflow.protocols.sql_client import SqlClient, SqlEngine
from metricflow_semantic_interfaces.type_enums.date_part import DatePart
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
