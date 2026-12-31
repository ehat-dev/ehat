from __future__ import annotations

import datetime

import pytest
from ehat_semantics.errors.error_classes import UnableToSatisfyQueryError

from ehat.data_table.ehat_table import EhatDataTable
from ehat.engine.ehat_engine import EhatQueryRequest
from tests_ehat.integration.conftest import IntegrationTestHelpers
from tests_ehat.sql.compare_data_table import check_data_tables_are_equal


@pytest.mark.duckdb_only
@pytest.mark.parametrize("offset_hours", [0, 2, -7])
def test_time_constraint_with_utc_offset(it_helpers: IntegrationTestHelpers, offset_hours: int) -> None:
    """The same instant selects the same rows, whichever offset it is written with."""
    start_time = datetime.datetime(2019, 12, 19)
    end_time = datetime.datetime(2019, 12, 20)
    time_zone = datetime.timezone(datetime.timedelta(hours=offset_hours))

    def query(start: datetime.datetime, end: datetime.datetime) -> EhatDataTable:
        result = it_helpers.ehat_engine.query(
            EhatQueryRequest.create(
                metric_names=["bookings"],
                group_by_names=["metric_time__day"],
                order_by_names=["metric_time__day"],
                time_constraint_start=start,
                time_constraint_end=end,
            )
        )
        if result.result_df is None or result.result_df.row_count == 0:
            pytest.fail("Expected bookings in the requested days.")
        return result.result_df

    check_data_tables_are_equal(
        expected_table=query(start_time, end_time),
        actual_table=query(
            start_time.replace(tzinfo=datetime.timezone.utc).astimezone(time_zone),
            end_time.replace(tzinfo=datetime.timezone.utc).astimezone(time_zone),
        ),
    )


@pytest.mark.duckdb_only
@pytest.mark.parametrize("group_by_name", ["listing__capacity_latest", "listing__created_at__day"])
def test_time_constraint_without_metric_time(it_helpers: IntegrationTestHelpers, group_by_name: str) -> None:
    """Without metrics, start and end times need `metric_time` in the group-by items or the filter."""
    start_time = datetime.datetime(2020, 1, 1)
    end_time = datetime.datetime(2020, 1, 2)

    with pytest.raises(UnableToSatisfyQueryError, match="add a `where` filter"):
        it_helpers.ehat_engine.query(
            EhatQueryRequest.create(
                group_by_names=[group_by_name], time_constraint_start=start_time, time_constraint_end=end_time
            )
        )

    result = it_helpers.ehat_engine.query(
        EhatQueryRequest.create(
            group_by_names=[group_by_name, "metric_time__day"],
            time_constraint_start=start_time,
            time_constraint_end=end_time,
        )
    )
    if result.result_df is None or result.result_df.row_count == 0:
        pytest.fail("Expected values when `metric_time` is requested.")
