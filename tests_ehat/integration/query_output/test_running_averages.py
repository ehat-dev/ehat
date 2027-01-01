"""Averages over a range of days, from the sum and the number of values of each day."""

from __future__ import annotations

import datetime
import logging
import re
from collections.abc import Iterator, Mapping, Sequence
from decimal import Decimal
from typing import Optional

import pytest
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration

from ehat.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest, OutputColumnOrderMode
from ehat.protocols.sql_client import SqlClient, SqlEngine
from ehat_semantic_interfaces.parsing.dir_to_model import parse_yaml_files_to_validation_ready_semantic_manifest
from ehat_semantic_interfaces.parsing.objects import YamlConfigFile
from tests_ehat.dataflow.optimizer.cumulative_pre_aggregation.test_cumulative_pre_aggregation_optimizer import (
    collect_subgraph,
)
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture

logger = logging.getLogger(__name__)

_RIDES_TABLE = "eh_test_running_average_rides"
_PLANS_TABLE = "eh_test_running_average_plans"

_Row = tuple[object, ...]

_JAN_30, _JAN_31, _FEB_1, _FEB_2, _FEB_3, _FEB_4, _FEB_5, _FEB_6 = (
    datetime.date(2020, 1, 30) + datetime.timedelta(days=days) for days in range(8)
)

# (day, rider, fare as an integer, tip as a decimal). On February 1 and 2, no fare is known. February 4 has no rides.
_RIDES: Sequence[tuple[datetime.date, str, Optional[int], Optional[Decimal]]] = (
    (_JAN_30, "a", 1, Decimal("0.10")),
    (_JAN_30, "b", 2, None),
    (_JAN_31, "a", 4, Decimal("0.20")),
    (_FEB_1, "b", None, None),
    (_FEB_2, "a", None, Decimal("0.25")),
    (_FEB_3, "b", 5, Decimal("1.05")),
    (_FEB_5, "a", 10, None),
    (_FEB_5, "b", 0, None),
    (_FEB_5, "b", 3, Decimal("0.01")),
)

_MANIFEST_YAML = """
project_configuration:
  time_spines:
    - node_relation: {schema_name: $schema, alias: mf_time_spine}
      primary_column: {name: ds, time_granularity: day}
---
semantic_model:
  name: rides
  node_relation: {schema_name: $schema, alias: $rides}
  defaults: {agg_time_dimension: ridden_on}
  entities:
    - {name: ride, type: primary, expr: ride_id}
    - {name: rider, type: foreign, expr: rider_id}
  dimensions:
    - {name: ridden_on, type: time, type_params: {time_granularity: day}}
---
semantic_model:
  name: plans
  node_relation: {schema_name: $schema, alias: $plans}
  primary_entity: plan_row
  entities:
    - {name: rider, type: natural, expr: rider_id}
  dimensions:
    - {name: plan, type: categorical}
    - {name: valid_from, type: time, type_params: {time_granularity: day, validity_params: {is_start: true}}}
    - {name: valid_to, type: time, type_params: {time_granularity: day, validity_params: {is_end: true}}}
"""


def _simple_metric(name: str, expr: str, agg: str = "average", type_params: str = "") -> str:
    return f"""---
metric:
  name: {name}
  type: simple
  type_params: {{expr: {expr}, metric_aggregation_params: {{semantic_model: rides, agg: {agg}}}{type_params}}}
"""


def _cumulative_metric(name: str, metric: str, type_params: str = "") -> str:
    return f"""---
metric:
  name: {name}
  type: cumulative
  type_params: {{cumulative_type_params: {{metric: {metric}{type_params}}}}}
"""


_RANGE_TYPE_PARAMS: Mapping[str, str] = {
    "last_2_days": ", window: 2 days",
    "month_to_date": ", grain_to_date: month",
    "all_time": "",
}

_METRICS_YAML = "".join(
    (
        _simple_metric("average_fare", "fare"),
        _simple_metric("average_tip", "tip"),
        _simple_metric("total_fare", "fare", agg="sum"),
        _simple_metric("average_fare_or_0", "fare", type_params=", join_to_timespine: true, fill_nulls_with: 0"),
        *(
            _cumulative_metric(f"{name}_{suffix}", f"{{name: {name}}}", type_params)
            for name in ("average_fare", "average_tip", "total_fare", "average_fare_or_0")
            for suffix, type_params in _RANGE_TYPE_PARAMS.items()
        ),
        _cumulative_metric(
            "average_fare_of_a", "{name: average_fare, filter: \"{{ Entity('rider') }} = 'a'\"}", ", window: 2 days"
        ),
        _cumulative_metric(
            "average_fare_since_february",
            "{name: average_fare, filter: \"{{ TimeDimension('metric_time', 'day') }} >= '2020-02-01'\"}",
        ),
        """---
metric:
  name: fare_change
  type: derived
  type_params:
    expr: today - day_before
    metrics:
      - {name: average_fare_last_2_days, alias: today}
      - {name: average_fare_last_2_days, alias: day_before, offset_window: 1 day}
---
metric:
  name: rounded_fare
  type: derived
  type_params: {expr: "ROUND(fare, 2)", metrics: [{name: average_fare_last_2_days, alias: fare}]}
---
metric:
  name: fare_by_plan
  type: derived
  type_params:
    expr: COALESCE(monthly_fare, 0) * 100 + COALESCE(yearly_fare, 0)
    metrics:
      - {name: average_fare_last_2_days, alias: monthly_fare, filter: "{{ Dimension('rider__plan') }} = 'monthly'"}
      - {name: average_fare_last_2_days, alias: yearly_fare, filter: "{{ Dimension('rider__plan') }} = 'yearly'"}
""",
    )
)


def _sql_literal(value: object) -> str:
    return "NULL" if value is None else str(value)


@pytest.fixture(scope="module")
def engine(
    sql_client: SqlClient, create_source_tables: None, ehat_test_configuration: EhatTestConfiguration
) -> Iterator[EhatEngine]:
    """An engine for the manifest above, with its own tables."""
    schema = ehat_test_configuration.ehat_source_schema
    rides = f"{schema}.{_RIDES_TABLE}"
    plans = f"{schema}.{_PLANS_TABLE}"
    for table in (rides, plans):
        sql_client.execute(f"DROP TABLE IF EXISTS {table}")
    sql_client.execute(
        f"CREATE TABLE {rides} (ride_id INT, rider_id VARCHAR(9), fare INT, tip DECIMAL(10, 2), ridden_on TIMESTAMP)"
    )
    ride_rows = ", ".join(
        f"({ride_id}, '{rider}', {_sql_literal(fare)}, {_sql_literal(tip)}, TIMESTAMP '{day}')"
        for ride_id, (day, rider, fare, tip) in enumerate(_RIDES)
    )
    sql_client.execute(f"INSERT INTO {rides} VALUES {ride_rows}")
    sql_client.execute(
        f"CREATE TABLE {plans} (rider_id VARCHAR(9), plan VARCHAR(9), valid_from TIMESTAMP, valid_to TIMESTAMP)"
    )
    # Rider 'b' changes to the yearly plan on January 31.
    sql_client.execute(
        f"INSERT INTO {plans} VALUES ('a', 'monthly', TIMESTAMP '2019-01-01', NULL)"
        ", ('b', 'monthly', TIMESTAMP '2019-01-01', TIMESTAMP '2020-01-31')"
        ", ('b', 'yearly', TIMESTAMP '2020-01-31', NULL)"
    )
    contents = (
        (_MANIFEST_YAML + _METRICS_YAML)
        .replace("$schema", schema)
        .replace("$rides", _RIDES_TABLE)
        .replace("$plans", _PLANS_TABLE)
    )
    manifest = parse_yaml_files_to_validation_ready_semantic_manifest(
        [YamlConfigFile(filepath="rides.yaml", contents=contents)]
    ).semantic_manifest
    yield EhatEngineTestFixture.from_parameters(sql_client, manifest).ehat_engine

    for table in (rides, plans):
        sql_client.execute(f"DROP TABLE {table}")


def _request(
    metric_names: Sequence[str],
    group_by_names: Sequence[str],
    optimizations: frozenset[DataflowPlanOptimization] = DataflowPlanOptimization.all_optimizations(),
) -> EhatQueryRequest:
    return EhatQueryRequest.create(
        metric_names=metric_names,
        group_by_names=group_by_names,
        time_constraint_start=datetime.datetime(2020, 1, 30),
        time_constraint_end=datetime.datetime(2020, 2, 6),
        dataflow_plan_optimizations=optimizations,
        output_column_order_mode=OutputColumnOrderMode.INPUT_ORDER,
    )


def _comparable(value: object) -> str:
    """Write a value so that an equal number of another type, e.g. 1, 1.0 or Decimal('1.00'), is the same text."""
    try:
        return f"{float(str(value)):.9f}"
    except ValueError:
        # A day can be a date or a timestamp, e.g. '2020-02-01 00:00:00'.
        return str(value).removesuffix(" 00:00:00")


def _check_rows(
    engine: EhatEngine,
    caplog: pytest.LogCaptureFixture,
    metric_names: Sequence[str],
    group_by_names: Sequence[str],
    expected_rows: Sequence[_Row],
) -> None:
    """Check the rows from January 30 to February 6, without and with dataflow plan optimizers."""
    expected = sorted(tuple(_comparable(value) for value in row) for row in expected_rows)
    for optimizations in (frozenset[DataflowPlanOptimization](), DataflowPlanOptimization.all_optimizations()):
        with caplog.at_level(logging.ERROR):
            result = engine.query(_request(metric_names, group_by_names, optimizations)).result_df
        # An optimizer that fails is skipped, and only the log shows it.
        errors = [record.getMessage() for record in caplog.records if record.levelno >= logging.ERROR]
        if errors:
            pytest.fail(f"Errors were logged: {errors}")
        if result is None:
            pytest.fail("The query has no result")
        actual = sorted(tuple(_comparable(value) for value in row) for row in result.rows)
        if actual != expected:
            pytest.fail(f"With {optimizations or 'no optimizations'}, expected {expected}, got {actual}")


def _range_start(suffix: str, day: datetime.date) -> datetime.date:
    return {
        "last_2_days": day - datetime.timedelta(days=1),
        "month_to_date": day.replace(day=1),
        "all_time": datetime.date.min,
    }[suffix]


def _calculate_averages(
    suffix: str, riders: Sequence[str] = ("a", "b")
) -> Mapping[datetime.date, tuple[Optional[Decimal], Optional[Decimal], Optional[int]]]:
    """Return the average fare, average tip and total fare for the days with a ride in the range."""
    result = {}
    for day in (_JAN_30, _JAN_31, _FEB_1, _FEB_2, _FEB_3, _FEB_4, _FEB_5, _FEB_6):
        rides = [ride for ride in _RIDES if _range_start(suffix, day) <= ride[0] <= day and ride[1] in riders]
        if rides:
            fares = [fare for _, _, fare, _ in rides if fare is not None]
            tips = [tip for _, _, _, tip in rides if tip is not None]
            result[day] = (
                Decimal(sum(fares)) / len(fares) if fares else None,
                sum(tips, Decimal(0)) / len(tips) if tips else None,
                sum(fares) if fares else None,
            )
    return result


@pytest.mark.parametrize(
    "metric_name, expected_rows",
    [
        (
            "average_fare_last_2_days",
            (
                (_JAN_30, 1.5),
                (_JAN_31, 7 / 3),
                (_FEB_1, 4),
                (_FEB_2, None),
                (_FEB_3, 5),
                (_FEB_4, 5),
                (_FEB_5, 13 / 3),
                (_FEB_6, 13 / 3),
            ),
        ),
        (
            "average_tip_month_to_date",
            (
                (_JAN_30, 0.1),
                (_JAN_31, 0.15),
                (_FEB_1, None),
                (_FEB_2, 0.25),
                (_FEB_3, 0.65),
                (_FEB_4, 0.65),
                (_FEB_5, 1.31 / 3),
                (_FEB_6, 1.31 / 3),
            ),
        ),
    ],
)
def test_hand_calculated_rows(
    engine: EhatEngine, caplog: pytest.LogCaptureFixture, metric_name: str, expected_rows: Sequence[_Row]
) -> None:
    """A range without values has no average, and a day with two values counts twice."""
    _check_rows(engine, caplog, (metric_name,), ("metric_time__day",), expected_rows)


@pytest.mark.parametrize("suffix", tuple(_RANGE_TYPE_PARAMS))
def test_averages_and_total_by_day(engine: EhatEngine, caplog: pytest.LogCaptureFixture, suffix: str) -> None:
    """The averages and the total come from the same table, so they can use the same rows for each day."""
    _check_rows(
        engine,
        caplog,
        (f"average_fare_{suffix}", f"average_tip_{suffix}", f"total_fare_{suffix}"),
        ("metric_time__day",),
        tuple((day, *values) for day, values in _calculate_averages(suffix).items()),
    )


@pytest.mark.parametrize("suffix", tuple(_RANGE_TYPE_PARAMS))
def test_averages_by_rider(engine: EhatEngine, caplog: pytest.LogCaptureFixture, suffix: str) -> None:
    """Each rider has an average of their own, also if they have no ride on that day."""
    _check_rows(
        engine,
        caplog,
        (f"average_fare_{suffix}", f"average_tip_{suffix}"),
        ("metric_time__day", "rider"),
        tuple(
            (day, rider, *values[:2])
            for rider in ("a", "b")
            for day, values in _calculate_averages(suffix, (rider,)).items()
        ),
    )


@pytest.mark.parametrize("suffix", tuple(_RANGE_TYPE_PARAMS))
def test_averages_by_month(engine: EhatEngine, caplog: pytest.LogCaptureFixture, suffix: str) -> None:
    """A month has the average of its first day."""
    averages = _calculate_averages(suffix)
    _check_rows(
        engine,
        caplog,
        (f"average_fare_{suffix}", f"average_tip_{suffix}"),
        ("metric_time__month",),
        ((datetime.date(2020, 1, 1), *averages[_JAN_30][:2]), (_FEB_1, *averages[_FEB_1][:2])),
    )


def test_average_by_dimension_that_changes(engine: EhatEngine, caplog: pytest.LogCaptureFixture) -> None:
    """The reported day decides the plan, so the plans are joined after the range of days."""
    _check_rows(
        engine,
        caplog,
        ("average_fare_last_2_days",),
        ("metric_time__day", "rider__plan"),
        (
            (_JAN_30, "monthly", 1.5),
            (_JAN_31, "monthly", 2.5),
            (_JAN_31, "yearly", 2),
            (_FEB_1, "monthly", 4),
            (_FEB_1, "yearly", None),
            (_FEB_2, "monthly", None),
            (_FEB_2, "yearly", None),
            (_FEB_3, "monthly", None),
            (_FEB_3, "yearly", 5),
            (_FEB_4, "yearly", 5),
            (_FEB_5, "monthly", 10),
            (_FEB_5, "yearly", 1.5),
            (_FEB_6, "monthly", 10),
            (_FEB_6, "yearly", 1.5),
        ),
    )


def test_averages_with_different_filters(engine: EhatEngine, caplog: pytest.LogCaptureFixture) -> None:
    """Filters on the rider and on the day of the ride, next to the same average without a filter."""
    of_a = _calculate_averages("last_2_days", ("a",))
    month_to_date = _calculate_averages("month_to_date")
    all_time = _calculate_averages("all_time")
    _check_rows(
        engine,
        caplog,
        ("average_fare_of_a", "average_fare_since_february", "average_fare_all_time"),
        ("metric_time__day",),
        tuple(
            (day, of_a[day][0] if day in of_a else None, month_to_date[day][0] if day >= _FEB_1 else None, average)
            for day, (average, _, _) in all_time.items()
        ),
    )


def test_averages_with_filters_after_range(engine: EhatEngine, caplog: pytest.LogCaptureFixture) -> None:
    """The plan depends on the reported day, so both averages can use the same rows, with different filters."""
    _check_rows(
        engine,
        caplog,
        ("fare_by_plan",),
        ("metric_time__day",),
        (
            (_JAN_30, 150),
            (_JAN_31, 252),
            (_FEB_1, 400),
            (_FEB_2, 0),
            (_FEB_3, 5),
            (_FEB_4, 5),
            (_FEB_5, 1001.5),
            (_FEB_6, 1001.5),
        ),
    )


def test_average_with_fill(engine: EhatEngine, caplog: pytest.LogCaptureFixture) -> None:
    """Only a range without values is filled."""
    averages = _calculate_averages("last_2_days")
    _check_rows(
        engine,
        caplog,
        ("average_fare_or_0_last_2_days", "average_fare_last_2_days"),
        ("metric_time__day",),
        tuple((day, average or 0, average) for day, (average, _, _) in averages.items()),
    )


def test_change_from_day_before(engine: EhatEngine, caplog: pytest.LogCaptureFixture) -> None:
    """An average next to the same average with an offset."""
    _check_rows(
        engine,
        caplog,
        ("fare_change",),
        ("metric_time__day",),
        (
            (_JAN_30, None),
            (_JAN_31, 7 / 3 - 1.5),
            (_FEB_1, 4 - 7 / 3),
            (_FEB_2, None),
            (_FEB_3, None),
            (_FEB_4, 0),
            (_FEB_5, 13 / 3 - 5),
            (_FEB_6, 0),
        ),
    )


@pytest.mark.parametrize("suffix", tuple(_RANGE_TYPE_PARAMS))
def test_sql_adds_up_each_day_first(engine: EhatEngine, suffix: str) -> None:
    """The range is joined to one row per day, with the sum and the number of values."""
    sql = engine.explain(_request((f"average_fare_{suffix}",), ("metric_time__day",))).sql_statement.sql
    for expected in ("SUM(fare)", "COUNT(fare)"):
        if expected not in sql:
            pytest.fail(f"{expected} is missing in:\n{sql}")
    if "AVG(" in sql:
        pytest.fail(f"Every row is joined to every day in:\n{sql}")


@pytest.mark.parametrize(
    "group_by_names, expected",
    [
        (("metric_time__day",), [True]),
        (("metric_time__day", "rider"), []),
        (("metric_time__day", "rider__plan"), []),
    ],
)
def test_entity_has_no_daily_step(engine: EhatEngine, group_by_names: Sequence[str], expected: Sequence[bool]) -> None:
    """There can be as many riders as rides on a day, and then adding up each day first isn't faster."""
    plan = engine.explain(_request(("average_fare_last_2_days",), group_by_names)).dataflow_plan
    nodes = collect_subgraph(collect_subgraph(plan.sink_node).join_over_time_nodes[0].parent_node).aggregate_nodes
    if [node.split_averages for node in nodes] != expected:
        pytest.fail(f"Expected {expected=} in:\n{plan.structure_text()}")


def test_average_can_be_rounded(engine: EhatEngine, caplog: pytest.LogCaptureFixture) -> None:
    """PostgreSQL can round an average of integers to 2 digits, but not a floating-point number."""
    _check_rows(
        engine,
        caplog,
        ("rounded_fare",),
        ("metric_time__day",),
        (
            (_JAN_30, 1.5),
            (_JAN_31, 2.33),
            (_FEB_1, 4),
            (_FEB_2, None),
            (_FEB_3, 5),
            (_FEB_4, 5),
            (_FEB_5, 4.33),
            (_FEB_6, 4.33),
        ),
    )


@pytest.mark.parametrize("sql_engine", tuple(SqlEngine))
def test_division(engine: EhatEngine, sql_client: SqlClient, sql_engine: SqlEngine) -> None:
    """In ClickHouse, a decimal number divided by an integer is rounded to the digits of the decimal number."""
    plan = engine.explain(_request(("average_fare_last_2_days",), ("metric_time__day",))).dataflow_plan
    sql_plan = engine._to_sql_plan_converter.convert_to_sql_plan(
        sql_engine_type=sql_engine, dataflow_plan_node=plan.sink_node
    ).sql_plan
    sql = sql_client.sql_plan_renderer.render_sql_plan(sql_plan).sql
    has_casts = re.search(r"CAST\(SUM\(\S+\) AS [A-Z ]+\) / CAST\(NULLIF\(SUM\(\S+\), 0\) AS ", sql) is not None
    has_sums = re.search(r"SUM\(\S+\) / SUM\(\S+__count\)", sql) is not None
    is_checked_engine = sql_engine in (SqlEngine.DUCKDB, SqlEngine.POSTGRES)
    if (has_casts, has_sums) != (not is_checked_engine, is_checked_engine):
        pytest.fail(f"Unexpected division for {sql_engine} in:\n{sql}")
