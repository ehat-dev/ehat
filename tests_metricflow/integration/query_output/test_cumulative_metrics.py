from __future__ import annotations

import datetime
import logging

import pytest
from _pytest.fixtures import FixtureRequest
from metricflow_semantics.test_helpers.config_helpers import MetricFlowTestConfiguration

from metricflow.engine.metricflow_engine import MetricFlowQueryRequest
from metricflow.protocols.sql_client import SqlClient
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow_semantic_interfaces.test_utils import as_datetime
from tests_metricflow.integration.conftest import IntegrationTestHelpers
from tests_metricflow.snapshot_utils import assert_str_snapshot_equal

logger = logging.getLogger(__name__)


@pytest.mark.parametrize("start, expected", [("2020-04-01", (8000, 12000)), ("2020-04-02", (12000,))])
def test_all_time_balance_with_overlapping_ranges(
    it_helpers: IntegrationTestHelpers, start: str, expected: tuple[int, ...]
) -> None:
    """A later first output date must not exclude March revenue from the April 2 balance."""
    day = "revenue_instance__ds__day"
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["revenue_all_time"],
            group_by_names=[day],
            order_by_names=[day],
            time_constraint_start=as_datetime(start),
            time_constraint_end=as_datetime("2020-04-02"),
        )
    ).result_df
    if result is None or tuple(row[1] for row in result.rows) != expected:
        pytest.fail(f"Unexpected all-time balances from {start}: {result}")


@pytest.mark.parametrize("groups", [("metric_time__day",), ("metric_time__week", "booking__ds__day")])
def test_all_time_offset_mid_month(it_helpers: IntegrationTestHelpers, groups: tuple[str, ...]) -> None:
    """Each requested day needs the month-opening balance, even when the first is outside the output range."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_all_time_at_start_of_month"],
            group_by_names=groups,
            order_by_names=[groups[-1]],
            time_constraint_start=as_datetime("2020-01-15"),
            time_constraint_end=as_datetime("2020-01-20"),
        )
    ).result_df
    if result is None:
        pytest.fail("Missing offset balances")
    day_index = result.with_lower_case_column_names().column_name_index(groups[-1])
    expected = tuple((datetime.datetime(2020, 1, day), 36) for day in range(15, 21))
    if tuple((row[day_index], row[-1]) for row in result.rows) != expected:
        pytest.fail(f"Expected six days of opening balances, got {result}")


@pytest.mark.parametrize("filter_by_day", [False, True])
def test_all_time_total_with_date_constraint(it_helpers: IntegrationTestHelpers, filter_by_day: bool) -> None:
    """A range selects the running total on its last day, with or without a filter on the same day."""
    day = as_datetime("2020-04-02")
    timestamp_type = it_helpers.sql_client.sql_plan_renderer.expr_renderer.timestamp_data_type
    day_filter = f"{{{{ TimeDimension('revenue_instance__ds', 'day') }}}} = CAST('2020-04-02' AS {timestamp_type})"
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["revenue_all_time"],
            where_constraints=[day_filter] if filter_by_day else None,
            time_constraint_start=day,
            time_constraint_end=day,
        )
    ).result_df
    if result is None or result.rows != ((12000,),):
        pytest.fail(f"Expected 12000, got {result}")


@pytest.mark.parametrize("grain, date", [("month", "2020-04-01"), ("year", "2020-01-01")])
def test_all_time_total_with_coarse_date_filter(it_helpers: IntegrationTestHelpers, grain: str, date: str) -> None:
    """The April 1 running total excludes April 2 revenue, even if the filter only names the month or year."""
    timestamp_type = it_helpers.sql_client.sql_plan_renderer.expr_renderer.timestamp_data_type
    date_filter = f"{{{{ TimeDimension('revenue_instance__ds', '{grain}') }}}} = CAST('{date}' AS {timestamp_type})"
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["revenue_all_time"],
            where_constraints=[date_filter],
            time_constraint_start=as_datetime("2020-01-01"),
            time_constraint_end=as_datetime("2020-04-01"),
        )
    ).result_df
    if result is None or result.rows != ((8000,),):
        pytest.fail(f"Expected 8000, got {result}")


@pytest.mark.sql_engine_snapshot
def test_simple_cumulative_metric(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Tests a query of a cumulative metric with a monthly window and a time constraint adjustment."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["trailing_2_months_revenue"],
            group_by_names=["metric_time"],
            order_by_names=["metric_time"],
            time_constraint_start=datetime.datetime(2020, 2, 1),
            time_constraint_end=datetime.datetime(2020, 4, 30),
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


@pytest.mark.parametrize("day_key", ["metric_time__day", "revenue_instance__ds__day"])
@pytest.mark.parametrize(
    "metric, start, expected",
    [
        ("trailing_2_months_revenue", "2020-04-01", (3000, 7000)),
        ("revenue_all_time", "2020-04-01", (8000, 12000)),
        ("revenue_mtd", "2021-01-03", (3000, 4000)),
    ],
)
def test_bounded_cumulative_history(
    it_helpers: IntegrationTestHelpers, day_key: str, metric: str, start: str, expected: tuple[int, int]
) -> None:
    """The first reported day includes earlier transactions, even when that day has no revenue."""
    first_day = as_datetime(start)
    second_day = first_day + datetime.timedelta(days=1)
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=[metric],
            group_by_names=[day_key],
            order_by_names=[day_key],
            time_constraint_start=first_day,
            time_constraint_end=second_day,
        )
    ).result_df
    assert result is not None, "Expected cumulative revenue results."
    assert result.rows == ((first_day, expected[0]), (second_day, expected[1])), "Expected both daily balances."


def test_bounded_cumulative_total_without_time_group(it_helpers: IntegrationTestHelpers) -> None:
    """Without a time group, the total includes earlier transactions and ends on the last requested day."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["revenue_all_time"],
            time_constraint_start=as_datetime("2020-04-01"),
            time_constraint_end=as_datetime("2020-04-02"),
            # Keep the expanded and requested ranges in separate subqueries.
            sql_optimization_level=SqlOptimizationLevel.O3,
        )
    ).result_df
    assert result is not None, "Expected cumulative revenue results."
    assert result.rows == ((12000,),), "Expected the April 2 balance, including March revenue."


@pytest.mark.sql_engine_snapshot
def test_multiple_cumulative_metrics(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Tests a query with multiple cumulative metrics to ensure date selections align."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["revenue_all_time", "trailing_2_months_revenue"],
            group_by_names=["metric_time"],
            order_by_names=["metric_time"],
            time_constraint_start=datetime.datetime(2020, 3, 31),
            time_constraint_end=datetime.datetime(2020, 5, 31),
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
def test_non_additive_cumulative_metric(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Tests a query with a non-additive cumulative metric to ensure the non-additive constraint is applied."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["every_two_days_bookers"],
            group_by_names=["metric_time"],
            order_by_names=["metric_time"],
            time_constraint_start=datetime.datetime(2019, 12, 31),
            time_constraint_end=datetime.datetime(2020, 1, 3),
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
def test_grain_to_date_cumulative_metric(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Tests a month to date cumulative metric with a constraint to ensure all necessary input data is included."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["revenue_mtd"],
            group_by_names=["metric_time"],
            order_by_names=["metric_time"],
            time_constraint_start=datetime.datetime(2021, 1, 3),
            time_constraint_end=datetime.datetime(2021, 1, 6),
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
def test_cumulative_metric_with_non_adjustable_filter(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Tests a cumulative metric with a filter that cannot be adjusted to ensure all data is included."""
    # Handle ds expression based on engine to support Trino.
    first_ds_expr = f"CAST('2020-03-15' AS {sql_client.sql_plan_renderer.expr_renderer.timestamp_data_type})"
    second_ds_expr = f"CAST('2020-04-30' AS {sql_client.sql_plan_renderer.expr_renderer.timestamp_data_type})"
    where_constraint = f"{{{{ TimeDimension('metric_time', 'day') }}}} = {first_ds_expr} or"
    where_constraint += f" {{{{ TimeDimension('metric_time', 'day') }}}} = {second_ds_expr}"

    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["trailing_2_months_revenue"],
            group_by_names=["metric_time"],
            order_by_names=["metric_time"],
            where_constraints=[where_constraint],
            time_constraint_end=as_datetime("2020-12-31"),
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
def test_cumulative_metric_with_metric_definition_filter(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Tests a cumulative metric that has a filter defined in the YAML metric definition."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["trailing_2_months_revenue_with_filter"],
            group_by_names=["metric_time"],
            order_by_names=["metric_time"],
            time_constraint_start=datetime.datetime(2020, 2, 1),
            time_constraint_end=datetime.datetime(2020, 4, 30),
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
