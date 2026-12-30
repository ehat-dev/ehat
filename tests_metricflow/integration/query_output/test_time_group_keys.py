from __future__ import annotations

import datetime
import logging

import pytest
from metricflow_semantics.specs.query_param_implementations import TimeDimensionParameter

from metricflow.engine.metricflow_engine import MetricFlowQueryRequest, OutputColumnOrderMode
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from metricflow_semantic_interfaces.type_enums.date_part import DatePart
from metricflow_semantic_interfaces.type_enums.time_granularity import TimeGranularity
from tests_metricflow.fixtures.manifest_fixtures import MetricFlowEngineTestFixture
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


@pytest.mark.parametrize("level", SqlOptimizationLevel)
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("grain", ["day", "week"])
def test_sparse_snapshot_per_user_and_time_tuple(
    it_helpers: IntegrationTestHelpers, grain: str, reverse: bool, level: SqlOptimizationLevel
) -> None:
    """Keep all balances tied at each user's last available date in each time group."""
    keys = ("metric_time__month", f"metric_time__{grain}")
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            output_column_order_mode=OutputColumnOrderMode.INPUT_ORDER,
            metric_names=("current_account_balance_by_user",),
            group_by_names=keys[::-1] if reverse else keys,
            sql_optimization_level=level,
        )
    )
    assert result.result_df is not None
    expected = it_helpers.sql_client.query(
        f"""
        WITH snapshots AS (
            SELECT date_trunc('month', ds) AS metric_time__month,
                   date_trunc('{grain}', ds) AS metric_time__{grain},
                   account_balance
            FROM {it_helpers.source_schema}.fct_accounts
            QUALIFY ds = max(ds) OVER (PARTITION BY user_id, metric_time__month, metric_time__{grain})
        )
        SELECT metric_time__month, metric_time__{grain}, sum(account_balance) AS current_account_balance_by_user
        FROM snapshots
        GROUP BY 1, 2
        """
    )
    assert tuple(result.result_df.column_names[:-1]) == (keys[::-1] if reverse else keys)
    assert_data_tables_equal(result.result_df, expected)


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("level", SqlOptimizationLevel)
def test_named_snapshot_date_and_extracted_day(
    it_helpers: IntegrationTestHelpers, reverse: bool, level: SqlOptimizationLevel
) -> None:
    """An explicit model dimension and a date part on metric time both partition the first snapshot."""
    keys = (
        TimeDimensionParameter(name="account__ds", grain="week"),
        TimeDimensionParameter(name="metric_time", date_part=DatePart.DOW),
    )
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            output_column_order_mode=OutputColumnOrderMode.INPUT_ORDER,
            metric_names=("total_account_balance_first_day",),
            sql_optimization_level=level,
            group_by=keys[::-1] if reverse else keys,
        )
    )
    assert result.result_df is not None
    # Week and weekday together identify a single date, including sparse weeks.
    expected = it_helpers.sql_client.query(
        f"""
        SELECT date_trunc('week', ds) AS account__ds__week,
               isodow(ds) AS metric_time__extract_dow,
               sum(account_balance) AS total_account_balance_first_day
        FROM {it_helpers.source_schema}.fct_accounts
        GROUP BY ds
        """
    )
    columns = ("account__ds__week", "metric_time__extract_dow")
    assert tuple(result.result_df.column_names[:-1]) == (columns[::-1] if reverse else columns)
    assert_data_tables_equal(result.result_df, expected)


@pytest.mark.parametrize(
    "metric, grain, expected_time, expected_value",
    [
        ("subdaily_join_to_time_spine_metric", "hour", datetime.datetime(2020, 1, 1, 1), 1),
        ("current_account_balance_by_user", "week", datetime.datetime(2019, 12, 30), 12),
    ],
)
def test_missing_custom_calendar_mapping(
    it_helpers: IntegrationTestHelpers, metric: str, grain: str, expected_time: datetime.datetime, expected_value: int
) -> None:
    """A missing custom date must not discard an hour's fact or tied balances at the last snapshot."""
    import duckdb

    statement = it_helpers.mf_engine.explain(
        MetricFlowQueryRequest.create(
            metric_names=(metric,),
            group_by_names=(f"metric_time__{grain}", "metric_time__alien_day"),
            output_column_order_mode=OutputColumnOrderMode.INPUT_ORDER,
        )
    ).sql_statement
    # Use an isolated calendar with no mapping for the facts, leaving the shared test fixtures untouched.
    with duckdb.connect() as db:
        db.execute(f"CREATE SCHEMA {it_helpers.source_schema}")
        db.execute(f"SET schema = '{it_helpers.source_schema}'")
        db.execute("CREATE TABLE mf_time_spine (ds TIMESTAMP, alien_day TIMESTAMP)")
        db.execute("CREATE TABLE mf_time_spine_hour AS SELECT TIMESTAMP '2020-01-01 01:00:00' AS ts")
        db.execute("CREATE TABLE dim_users AS SELECT ts AS archived_at FROM mf_time_spine_hour")
        db.execute(
            """
            CREATE TABLE fct_accounts AS
            SELECT * FROM (VALUES (TIMESTAMP '2020-01-01', 'a', 1), (TIMESTAMP '2020-01-02', 'a', 5),
                                  (TIMESTAMP '2020-01-02', 'a', 7)) AS balances(ds, user_id, account_balance)
            """
        )
        assert db.execute(statement.sql).fetchall() == [(expected_time, None, expected_value)]


def test_snapshot_partition_uses_only_local_snapshot_dates(
    it_helpers: IntegrationTestHelpers, simple_semantic_manifest: PydanticSemanticManifest
) -> None:
    """A separate aggregation date and a joined model's same-named date do not partition snapshots."""
    manifest = simple_semantic_manifest.copy(deep=True)
    accounts = next(model for model in manifest.semantic_models if model.name == "accounts_source")
    # Use the month-start column as a second date at the same base grain as the snapshot date.
    month_start = next(dim for dim in accounts.dimensions if dim.name == "ds_month")
    assert month_start.type_params is not None
    month_start.type_params.time_granularity = TimeGranularity.DAY
    metric = next(item for item in manifest.metrics if item.name == "total_account_balance_first_day")
    params = metric.type_params.metric_aggregation_params
    assert params is not None
    params.agg_time_dimension = month_start.name
    engine = MetricFlowEngineTestFixture.from_parameters(it_helpers.sql_client, manifest).metricflow_engine
    result = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=(metric.name,),
            group_by_names=("metric_time__day", "user__ds__day", "account__ds__week", "account__ds__month"),
        )
    )
    assert result.result_df is not None
    expected = it_helpers.sql_client.query(
        f"""
        WITH first_snapshots AS (
            SELECT ds_month, user_id, account_balance, date_trunc('week', ds) AS account__ds__week,
                   date_trunc('month', ds) AS account__ds__month
            FROM {it_helpers.source_schema}.fct_accounts
            QUALIFY ds = min(ds) OVER (PARTITION BY account__ds__week, account__ds__month)
        )
        SELECT a.ds_month AS metric_time__day, u.ds AS user__ds__day, a.account__ds__week, a.account__ds__month,
               sum(a.account_balance) AS total_account_balance_first_day
        FROM first_snapshots a LEFT JOIN {it_helpers.source_schema}.dim_users u ON a.user_id = u.user_id
        GROUP BY 1, 2, 3, 4
        """
    )
    assert_data_tables_equal(result.result_df, expected)


@pytest.mark.parametrize("level", SqlOptimizationLevel)
@pytest.mark.parametrize(
    "metric, dimension",
    [("archived_users", "metric_time"), ("subdaily_join_to_time_spine_metric", "user__archived_at")],
)
def test_date_part_includes_full_last_day(
    it_helpers: IntegrationTestHelpers, level: SqlOptimizationLevel, metric: str, dimension: str
) -> None:
    """A day number has no grain. An inclusive calendar date must include all twelve hourly events."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=(metric,),
            group_by=(TimeDimensionParameter(dimension, date_part=DatePart.DAY),),
            time_constraint_start=datetime.datetime(2020, 1, 1),
            time_constraint_end=datetime.datetime(2020, 1, 1),
            sql_optimization_level=level,
        )
    ).result_df
    assert result is not None
    assert result.rows == ((1, 12),)
