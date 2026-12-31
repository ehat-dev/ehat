from __future__ import annotations

import datetime
import logging

import pytest
from metricflow_semantics.specs.query_param_implementations import TimeDimensionParameter

from metricflow.engine.metricflow_engine import MetricFlowQueryRequest, OutputColumnOrderMode
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow_semantic_interfaces.type_enums.date_part import DatePart
from tests_metricflow.integration.conftest import IntegrationTestHelpers
from tests_metricflow.sql.compare_data_table import assert_data_tables_equal

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.duckdb_only


@pytest.mark.parametrize("level", SqlOptimizationLevel)
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "month_key, month_expression, month_column",
    [
        (
            TimeDimensionParameter(name="metric_time", grain="month"),
            "date_trunc('month', spine.ds)",
            "metric_time__month",
        ),
        (
            TimeDimensionParameter(name="metric_time", date_part=DatePart.MONTH),
            "month(spine.ds)",
            "metric_time__extract_month",
        ),
    ],
)
def test_join_to_spine_across_month_boundary(
    it_helpers: IntegrationTestHelpers,
    reverse: bool,
    level: SqlOptimizationLevel,
    month_key: TimeDimensionParameter,
    month_expression: str,
    month_column: str,
) -> None:
    """A week spanning December and January must not repeat January bookings in December."""
    keys = (TimeDimensionParameter(name="metric_time", grain="week"), month_key)
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            output_column_order_mode=OutputColumnOrderMode.INPUT_ORDER,
            metric_names=("bookings_fill_nulls_with_0",),
            group_by=keys[::-1] if reverse else keys,
            sql_optimization_level=level,
        )
    )
    assert result.result_df is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT date_trunc('week', spine.ds) AS metric_time__week,
               {month_expression} AS {month_column},
               count(bookings.ds) AS bookings_fill_nulls_with_0
        FROM {it_helpers.source_schema}.mf_time_spine AS spine
        LEFT JOIN {it_helpers.source_schema}.fct_bookings AS bookings ON bookings.ds = spine.ds
        GROUP BY 1, 2
        """
    )
    columns = ("metric_time__week", month_column)
    assert tuple(result.result_df.column_names[:-1]) == (columns[::-1] if reverse else columns)
    assert_data_tables_equal(result.result_df, expected)


@pytest.mark.parametrize("reverse", [False, True])
def test_missing_custom_calendar_mapping(it_helpers: IntegrationTestHelpers, reverse: bool) -> None:
    """A missing custom date must not discard an hour's fact."""
    import duckdb

    keys = ("metric_time__hour", "metric_time__alien_day")
    statement = it_helpers.mf_engine.explain(
        MetricFlowQueryRequest.create(
            metric_names=("subdaily_join_to_time_spine_metric",),
            group_by_names=keys[::-1] if reverse else keys,
            output_column_order_mode=OutputColumnOrderMode.INPUT_ORDER,
        )
    ).sql_statement
    # Use an isolated calendar with no mapping for the fact, leaving the shared test fixtures untouched.
    with duckdb.connect() as db:
        db.execute(f"CREATE SCHEMA {it_helpers.source_schema}")
        db.execute(f"SET schema = '{it_helpers.source_schema}'")
        db.execute("CREATE TABLE mf_time_spine (ds TIMESTAMP, alien_day TIMESTAMP)")
        db.execute("CREATE TABLE mf_time_spine_hour AS SELECT TIMESTAMP '2020-01-01 01:00:00' AS ts")
        db.execute("CREATE TABLE dim_users AS SELECT ts AS archived_at FROM mf_time_spine_hour")
        hour = datetime.datetime(2020, 1, 1, 1)
        assert db.execute(statement.sql).fetchall() == [(None, hour, 1) if reverse else (hour, None, 1)]
