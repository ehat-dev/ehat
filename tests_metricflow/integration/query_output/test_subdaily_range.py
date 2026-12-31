from __future__ import annotations

import datetime
import logging

import pytest
from metricflow_semantics.specs.query_param_implementations import TimeDimensionParameter

from metricflow.engine.metricflow_engine import MetricFlowQueryRequest, OutputColumnOrderMode
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow_semantic_interfaces.type_enums.date_part import DatePart
from tests_metricflow.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.duckdb_only


@pytest.mark.parametrize("level", SqlOptimizationLevel)
@pytest.mark.parametrize("dimension", ["metric_time", "user__archived_at"])
@pytest.mark.parametrize("start_hour, end_hour, count", [(0, 0, 12), (2, 5, 4)])
def test_date_part_includes_full_last_day(
    it_helpers: IntegrationTestHelpers,
    level: SqlOptimizationLevel,
    dimension: str,
    start_hour: int,
    end_hour: int,
    count: int,
) -> None:
    """A day number has no grain. Include all twelve hours for a calendar date, but honor explicit clock times."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("archived_users",),
            group_by=(TimeDimensionParameter(dimension, date_part=DatePart.DAY),),
            time_constraint_start=datetime.datetime(2020, 1, 1, start_hour),
            time_constraint_end=datetime.datetime(2020, 1, 1, end_hour),
            sql_optimization_level=level,
        )
    ).result_df
    assert result is not None
    assert result.rows == ((1, count),)


@pytest.mark.parametrize("level", SqlOptimizationLevel)
@pytest.mark.parametrize(
    "grain_dimension, part_dimension", [("user__archived_at", "metric_time"), ("metric_time", "user__archived_at")]
)
@pytest.mark.parametrize("grain, day", [("hour", 1), ("month", 2)])
def test_explicit_grain_sets_bounds_with_day_part(
    it_helpers: IntegrationTestHelpers,
    level: SqlOptimizationLevel,
    grain_dimension: str,
    part_dimension: str,
    grain: str,
    day: int,
) -> None:
    """The explicit grain sets the range even when the other aggregation time key extracts the day."""
    bound = datetime.datetime(2020, 1, day)
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("archived_users",),
            group_by=(
                TimeDimensionParameter(grain_dimension, grain=grain),
                TimeDimensionParameter(part_dimension, date_part=DatePart.DAY),
            ),
            time_constraint_start=bound,
            time_constraint_end=bound,
            output_column_order_mode=OutputColumnOrderMode.INPUT_ORDER,
            sql_optimization_level=level,
        )
    ).result_df
    # All twelve events are on January 1 between 01:00 and noon, outside the midnight hour.
    expected = () if grain == "hour" else ((datetime.datetime(2020, 1, 1), 1, 12),)
    actual = result.rows if result is not None else None
    if actual != expected:
        pytest.fail(f"Expected {expected} for {grain_dimension} at {grain} grain, got {actual}")


@pytest.mark.parametrize("level", SqlOptimizationLevel)
@pytest.mark.parametrize("start_hour, end_hour, count", [(0, 0, 12), (2, 5, 4)])
def test_range_without_a_time_group(
    it_helpers: IntegrationTestHelpers, level: SqlOptimizationLevel, start_hour: int, end_hour: int, count: int
) -> None:
    """A total follows the same rules as a query for a date part: whole days for dates, but honor explicit clock times."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("archived_users",),
            time_constraint_start=datetime.datetime(2020, 1, 1, start_hour),
            time_constraint_end=datetime.datetime(2020, 1, 1, end_hour),
            sql_optimization_level=level,
        )
    ).result_df
    actual = result.rows if result is not None else None
    if actual != ((count,),):
        pytest.fail(f"Expected {count} for hours {start_hour} to {end_hour}, got {actual}")


@pytest.mark.parametrize("level", SqlOptimizationLevel)
def test_total_is_not_widened_to_default_grain(it_helpers: IntegrationTestHelpers, level: SqlOptimizationLevel) -> None:
    """The first metric is the same as `bookings`, except that it is weekly by default. That shouldn't change the range."""
    day = datetime.datetime(2019, 12, 19)
    totals = []
    for metric_name in ("bookings_fill_nulls_with_0", "bookings"):
        result = it_helpers.mf_engine.query(
            MetricFlowQueryRequest.create(
                metric_names=(metric_name,),
                time_constraint_start=day,
                time_constraint_end=day,
                sql_optimization_level=level,
            )
        ).result_df
        totals.append(result.rows if result is not None else None)
    if totals[0] != totals[1]:
        pytest.fail(f"Expected {totals[1]} for one day, got {totals[0]}")
