"""Date limits of metrics that look back, e.g. revenue a month ago, also limit the rows that are read from the table."""

from __future__ import annotations

import datetime
import logging
import re
from collections.abc import Iterator, Sequence
from typing import Optional

import pytest
from ehat_semantics.filters.time_constraint import TimeRangeConstraint
from ehat_semantics.sql.sql_table import SqlTable
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration

from ehat.data_table.ehat_table import EhatDataTable
from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from ehat_semantic_interfaces.parsing.dir_to_model import parse_yaml_files_to_validation_ready_semantic_manifest
from ehat_semantic_interfaces.parsing.objects import YamlConfigFile
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture
from tests_ehat.fixtures.sql_clients.ddl_sql_client import SqlClientWithDDLMethods

logger = logging.getLogger(__name__)

_TABLE = "eh_test_shifted_orders"
_HOURS_TABLE = "eh_test_shifted_hours"

_MANIFEST_YAML = """
project_configuration:
  time_spines:
    - node_relation: {schema_name: $schema, alias: mf_time_spine}
      primary_column: {name: ds, time_granularity: day}
    - node_relation: {schema_name: $schema, alias: $hours}
      primary_column: {name: ts, time_granularity: hour}
---
semantic_model:
  name: orders
  node_relation: {schema_name: $schema, alias: $orders}
  defaults: {agg_time_dimension: ordered_at}
  entities:
    - {name: order, type: primary, expr: order_id}
  dimensions:
    - {name: ordered_at, type: time, type_params: {time_granularity: day}}
    - {name: paid_at, type: time, type_params: {time_granularity: day}}
    - {name: paid_at_hour, type: time, expr: paid_at, type_params: {time_granularity: hour}}
    - {name: shop, type: categorical}
---
metric:
  name: revenue
  type: simple
  type_params: {expr: amount, metric_aggregation_params: {semantic_model: orders, agg: sum}}
---
metric:
  name: filled_revenue
  type: simple
  type_params:
    expr: amount
    metric_aggregation_params: {semantic_model: orders, agg: sum}
    join_to_timespine: true
    fill_nulls_with: 0
---
metric:
  name: weekly_revenue
  type: cumulative
  type_params: {cumulative_type_params: {metric: {name: revenue}, window: 7 days}}
---
metric:
  name: last_paid_revenue
  type: simple
  type_params:
    expr: amount
    metric_aggregation_params:
      semantic_model: orders
      agg: sum
      non_additive_dimension: {name: paid_at, window_choice: max}
---
metric:
  name: hourly_revenue
  type: simple
  type_params:
    expr: amount
    metric_aggregation_params: {semantic_model: orders, agg: sum, agg_time_dimension: paid_at_hour}
"""

_SHIFTS = {
    "a_week_ago": "offset_window: 7 days",
    "a_calendar_week_ago": "offset_window: 1 week",
    "a_day_ago": "offset_window: 86400000 milliseconds",
    "a_month_ago": "offset_window: 1 month",
    "a_year_ago": "offset_window: 1 year",
    "at_start_of_month": "offset_to_grain: month",
}
_INPUT_METRICS = ("revenue", "filled_revenue", "weekly_revenue", "last_paid_revenue", "hourly_revenue")
_FEBRUARY = (datetime.datetime(2020, 2, 1), datetime.datetime(2020, 2, 29))


@pytest.fixture(scope="module")
def engine(
    ddl_sql_client: SqlClientWithDDLMethods,
    create_source_tables: None,
    ehat_test_configuration: EhatTestConfiguration,
) -> Iterator[EhatEngine]:
    """An engine for a table with one order per day from 2019-01-01 until 2020-12-30. Each has a different amount.

    Each order is paid at 23:00 on the same day. The calendar of hours has only February 2020. Only the first one is from the shop 'closed'.
    """
    schema = ehat_test_configuration.ehat_source_schema
    first_day = datetime.datetime(2019, 1, 1)
    days = tuple(first_day + datetime.timedelta(days=i) for i in range(730))
    orders = EhatDataTable.create_from_rows(
        ("order_id", "amount", "shop", "ordered_at", "paid_at"),
        (
            (i, i * i + 1, "open" if i else "closed", day, day + datetime.timedelta(hours=23))
            for i, day in enumerate(days)
        ),
    )
    hours = EhatDataTable.create_from_rows(
        ("ts",), ((_FEBRUARY[0] + datetime.timedelta(hours=i),) for i in range(29 * 24))
    )
    tables = {SqlTable(schema, _TABLE): orders, SqlTable(schema, _HOURS_TABLE): hours}
    for table, data in tables.items():
        ddl_sql_client.execute(f"DROP TABLE IF EXISTS {table.sql}")
        ddl_sql_client.create_table_from_data_table(table, data)
    shifted_metrics = "".join(
        f"""
---
metric:
  name: {input_metric}_{name}
  type: derived
  type_params: {{expr: amount, metrics: [{{name: {input_metric}, alias: amount, {shift}}}]}}
"""
        for input_metric in _INPUT_METRICS
        for name, shift in _SHIFTS.items()
    )
    contents = _MANIFEST_YAML + shifted_metrics
    for name, value in {"$schema": schema, "$orders": _TABLE, "$hours": _HOURS_TABLE}.items():
        contents = contents.replace(name, value)
    manifest = parse_yaml_files_to_validation_ready_semantic_manifest(
        [YamlConfigFile(filepath="orders.yaml", contents=contents)]
    ).semantic_manifest
    yield EhatEngineTestFixture.from_parameters(ddl_sql_client, manifest).ehat_engine
    for table in tables:
        ddl_sql_client.execute(f"DROP TABLE {table.sql}")


def _query(
    engine: EhatEngine,
    metric_name: str,
    grain: str,
    bounds: Optional[tuple[datetime.datetime, datetime.datetime]],
    where_constraints: Sequence[str] = (),
) -> tuple[dict[str, str], str]:
    """Return the value by the start of the period, and the SQL."""
    request = EhatQueryRequest.create(
        metric_names=(metric_name,),
        group_by_names=(f"metric_time__{grain}",),
        where_constraints=where_constraints,
        time_constraint_start=bounds[0] if bounds else None,
        time_constraint_end=bounds[1] if bounds else None,
    )
    table = engine.query(request).result_df
    if table is None:
        pytest.fail("No result")
    return {str(period)[:10]: str(value) for period, value in table.rows}, engine.explain(request).sql_statement.sql


@pytest.mark.parametrize("grain", ["day", "week", "month"])
@pytest.mark.parametrize("shift", _SHIFTS)
@pytest.mark.parametrize("input_metric", ["revenue", "filled_revenue", "weekly_revenue"])
def test_same_values_as_without_a_limit(engine: EhatEngine, input_metric: str, shift: str, grain: str) -> None:
    """A limit selects periods. It doesn't change their values, e.g. for a month that is shorter than the month before."""
    metric_name = f"{input_metric}_{shift}"
    # These are whole weeks and a whole month.
    first, last = {
        "week": ("2020-02-03", "2020-03-01"),
        "day": ("2020-02-01", "2020-02-29"),
        "month": ("2020-02-01", "2020-02-29"),
    }[grain]
    values, sql = _query(
        engine, metric_name, grain, (datetime.datetime.fromisoformat(first), datetime.datetime.fromisoformat(last))
    )
    all_values, _ = _query(engine, metric_name, grain, None)
    expected = {period: value for period, value in all_values.items() if first <= period <= last}
    if not expected or values != expected:
        pytest.fail(f"Expected {expected}, got {values} from:\n{sql}")


def _check_table_limit(sql: str, first_date: str, last_date: str) -> None:
    """Checks the limit on the rows that are read from the table.

    E.g. for a last date of February 22, `ordered_at >= '2020-02-03' AND ordered_at < '2020-02-23'`. Engines that can't
    compare the column itself have `DATE_TRUNC('day', ordered_at) BETWEEN '2020-02-03' AND '2020-02-22'`. By hour, the
    dates in it have a time.
    """
    next_date = (datetime.date.fromisoformat(last_date) + datetime.timedelta(days=1)).isoformat()
    limit_on_column = rf"(\w+) >= '{first_date}' AND \1 < '{next_date}'"
    limit_on_period = rf"_at\) BETWEEN '{first_date}( 00:00:00)?' AND '{last_date}( 23:59:59)?'"
    # E.g. `CAST('2020-02-03' AS TIMESTAMP)` -> `'2020-02-03'`, as some engines need the type.
    sql_without_casts = re.sub(r"CAST\(('[^']*') AS \w+\)", r"\1", sql)
    if re.search(f"{limit_on_column}|{limit_on_period}", sql_without_casts) is None:
        pytest.fail(f"Expected a limit from {first_date} until {last_date} in:\n{sql}")


@pytest.mark.parametrize(
    "metric_name, first_date, last_date",
    [
        ("revenue_a_week_ago", "2020-02-03", "2020-02-22"),
        # The days until January 31 are for a February that is queried by month.
        ("revenue_a_month_ago", "2020-01-01", "2020-01-31"),
        ("revenue_a_year_ago", "2019-02-01", "2019-02-28"),
        ("revenue_at_start_of_month", "2020-02-01", "2020-02-29"),
        # These add up the 7 days until each day.
        ("weekly_revenue_a_week_ago", "2020-01-27", "2020-02-22"),
        ("revenue_a_calendar_week_ago", "2020-02-03", "2020-02-23"),
    ],
)
def test_limit_on_the_table(engine: EhatEngine, metric_name: str, first_date: str, last_date: str) -> None:
    """The query doesn't read all orders to find those of the earlier dates."""
    bounds = (datetime.datetime(2020, 2, 10), datetime.datetime(2020, 2, 29))
    _, sql = _query(engine, metric_name, "day", bounds)
    _check_table_limit(sql, first_date, last_date)


@pytest.mark.parametrize("grain", ["hour", "day", "month"])
def test_data_by_hour(engine: EhatEngine, grain: str) -> None:
    """The limit includes the last hours of the month before."""
    metric_name = "hourly_revenue_a_month_ago"
    values, sql = _query(engine, metric_name, grain, (_FEBRUARY[0], _FEBRUARY[1].replace(hour=23)))
    all_values, _ = _query(engine, metric_name, grain, None)
    expected = {period: value for period, value in all_values.items() if period.startswith("2020-02")}
    if not expected or values != expected:
        pytest.fail(f"Expected {expected}, got {values} from:\n{sql}")
    _check_table_limit(sql, "2020-01-01", "2020-01-31")


def test_last_week_of_the_supported_dates(engine: EhatEngine) -> None:
    """The last supported date is a Monday. The week before it still has seven days."""
    last_date = TimeRangeConstraint.ALL_TIME_END()
    _, sql = _query(engine, "revenue_a_calendar_week_ago", "week", (last_date, last_date))
    _check_table_limit(sql, "2040-12-24", "2040-12-30")


@pytest.mark.parametrize(
    "metric_name, where_constraints",
    [
        # Only the order that was paid last counts, and that isn't in February.
        pytest.param("last_paid_revenue_a_week_ago", (), id="latest_by_another_date"),
        # The days of February are filled because the shop has an order, which is from 2019.
        pytest.param(
            "filled_revenue_a_week_ago",
            ("{{ Dimension('order__shop') }} = 'closed' OR {{ TimeDimension('metric_time', 'day') }} = '2020-02-10'",),
            id="fill_if_any_order_matches",
        ),
    ],
)
def test_orders_of_other_dates_count(engine: EhatEngine, metric_name: str, where_constraints: Sequence[str]) -> None:
    """These need all orders, because those outside of the shifted dates change the result."""
    values, sql = _query(engine, metric_name, "day", _FEBRUARY, where_constraints)
    all_values, _ = _query(engine, metric_name, "day", None, where_constraints)
    expected = {period: value for period, value in all_values.items() if "2020-02-01" <= period <= "2020-02-29"}
    if not all_values or values != expected:
        pytest.fail(f"Expected {expected}, got {values} from:\n{sql}")
