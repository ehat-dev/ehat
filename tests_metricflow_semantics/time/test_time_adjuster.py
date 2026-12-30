from __future__ import annotations

import datetime
import logging
from typing import Dict, List, Sequence, Tuple

import pytest
import tabulate
from _pytest.fixtures import FixtureRequest
from metricflow_semantics.errors.error_classes import UnableToSatisfyQueryError
from metricflow_semantics.filters.time_constraint import TimeRangeConstraint
from metricflow_semantics.test_helpers.config_helpers import MetricFlowTestConfiguration
from metricflow_semantics.test_helpers.snapshot_helpers import assert_str_snapshot_equal
from metricflow_semantics.time.dateutil_adjuster import DateutilTimePeriodAdjuster

from metricflow_semantic_interfaces.type_enums import TimeGranularity

logger = logging.getLogger(__name__)


@pytest.fixture(scope="session")
def date_times_to_check() -> Sequence[datetime.datetime]:  # noqa: D103
    date_times = []
    # Cover leap years, non-leap years
    for year in (2000, 2000, 2021):
        start_date_time = datetime.datetime(year=year, month=1, day=1)
        end_date_time = datetime.datetime(year=year, month=12, day=31)
        current_date_time = start_date_time
        while True:
            date_times.append(current_date_time)
            current_date_time += datetime.timedelta(days=1)
            if current_date_time == end_date_time:
                break
    return date_times


@pytest.fixture(scope="session")
def grain_to_count_in_year() -> Dict[TimeGranularity, int]:
    """Returns the maximum number of times the given item occurs in a year."""
    return {
        TimeGranularity.DAY: 366,
        TimeGranularity.WEEK: 53,
        TimeGranularity.MONTH: 31,
        TimeGranularity.QUARTER: 4,
        TimeGranularity.YEAR: 1,
    }


def test_cumulative_history_before_default_start() -> None:
    """Neither a rolling window nor all-time accumulation should lose requested history."""
    adjuster = DateutilTimePeriodAdjuster()
    start = datetime.datetime(2000, 1, 1)
    rolling = adjuster.expand_time_constraint_for_cumulative_metric(
        TimeRangeConstraint(start_time=start, end_time=start), granularity=TimeGranularity.WEEK, count=1
    )
    if rolling is None or rolling.start_time != datetime.datetime(1999, 12, 25):
        pytest.fail(f"Expected a full week of history, got {rolling}")

    all_time = adjuster.expand_time_constraint_for_cumulative_metric(rolling, granularity=None, count=0)
    if all_time is not None:
        pytest.fail(f"Expected no source cutoff for all-time totals, got {all_time}")


@pytest.mark.parametrize("grain", [TimeGranularity.DAY, TimeGranularity.MONTH])
def test_lookback_before_year_one(grain: TimeGranularity) -> None:
    """Both day and calendar lookbacks should report an unsupported query instead of a date arithmetic error."""
    bounds = TimeRangeConstraint(start_time=datetime.datetime.min, end_time=datetime.datetime(1, 1, 2))
    with pytest.raises(UnableToSatisfyQueryError, match="lookback"):
        DateutilTimePeriodAdjuster().expand_time_constraint_for_cumulative_metric(bounds, granularity=grain, count=1)


def test_start_and_end_periods(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    date_times_to_check: Sequence[datetime.datetime],
) -> None:
    dateutil_adjuster = DateutilTimePeriodAdjuster()

    rows: List[Tuple[str, ...]] = []
    for date_time in date_times_to_check:
        for time_granularity in TimeGranularity:
            if time_granularity.to_int() < TimeGranularity.DAY.to_int():
                continue
            dateutil_start_of_period = dateutil_adjuster.adjust_to_start_of_period(time_granularity, date_time)
            dateutil_end_of_period = dateutil_adjuster.adjust_to_end_of_period(time_granularity, date_time)
            rows.append(
                (
                    date_time.isoformat(),
                    time_granularity.name,
                    dateutil_start_of_period.isoformat(),
                    dateutil_end_of_period.isoformat(),
                )
            )
    assert_str_snapshot_equal(
        request=request,
        snapshot_configuration=mf_test_configuration,
        snapshot_id="results",
        snapshot_str=tabulate.tabulate(rows, headers=["Date", "Grain", "Period Start", "Period End"]),
    )
