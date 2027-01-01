"""Medians of running totals by week, month or quarter, where each period has the value of its first day with rows."""

from __future__ import annotations

import datetime
import logging
from collections.abc import Iterator, Sequence
from typing import Optional

import pytest
from ehat_semantics.specs.query_param_implementations import DimensionOrEntityParameter, TimeDimensionParameter
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration

from ehat.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from ehat.protocols.sql_client import SqlClient
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from ehat_semantic_interfaces.parsing.dir_to_model import parse_yaml_files_to_validation_ready_semantic_manifest
from ehat_semantic_interfaces.parsing.objects import YamlConfigFile
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.duckdb_only

_ORDERS_TABLE = "eh_test_first_day_orders"
_SEGMENTS_TABLE = "eh_test_first_day_segments"

# Most groups have no orders on the first day of a period, and April has no orders at all. In February, the first order
# without a shop is after days without any orders. The customer 'small' is the first one in some periods.
_ORDER_ROWS = """
    (1, 'north', 'big', 10, TIMESTAMP '2020-01-01'), (2, 'north', 'small', 1, TIMESTAMP '2020-01-20'),
    (3, 'north', 'small', 2, TIMESTAMP '2020-02-10'), (4, 'north', 'big', 50, TIMESTAMP '2020-02-26'),
    (5, 'north', 'big', 70, TIMESTAMP '2020-03-31'), (6, 'south', 'small', 3, TIMESTAMP '2020-01-05'),
    (7, 'south', 'big', 20, TIMESTAMP '2020-01-28'), (8, 'south', 'big', 90, TIMESTAMP '2020-02-01'),
    (9, 'south', 'small', 4, TIMESTAMP '2020-02-29'), (10, 'south', 'big', 40, TIMESTAMP '2020-05-04'),
    (11, NULL, 'small', 2, TIMESTAMP '2020-02-12'), (12, NULL, 'big', 35, TIMESTAMP '2020-02-24'),
    (13, NULL, 'big', 60, TIMESTAMP '2020-05-31'), (14, 'east', 'big', 80, TIMESTAMP '2020-02-17')
"""
# The customer 'big' moves to the segment 'later' on a day without orders.
_SEGMENT_ROWS = """
    ('big', 'early', TIMESTAMP '2019-01-01', TIMESTAMP '2020-03-10'), ('big', 'later', TIMESTAMP '2020-03-10', NULL),
    ('small', 'early', TIMESTAMP '2019-01-01', NULL)
"""

_MANIFEST_YAML = """
project_configuration:
  time_spines:
    - node_relation: {schema_name: $schema, alias: mf_time_spine}
      primary_column: {name: ds, time_granularity: day}
---
semantic_model:
  name: orders
  node_relation: {schema_name: $schema, alias: $orders}
  defaults: {agg_time_dimension: ordered_at}
  entities:
    - {name: order, type: primary, expr: order_id}
    - {name: customer, type: foreign, expr: customer_id}
    - {name: has_no_rows, type: foreign, expr: shop}
  dimensions:
    - {name: ordered_at, type: time, type_params: {time_granularity: day}}
    - {name: shop, type: categorical}
---
semantic_model:
  name: segments
  node_relation: {schema_name: $schema, alias: $segments}
  primary_entity: segment_row
  entities:
    - {name: customer, type: natural, expr: customer_id}
  dimensions:
    - {name: segment, type: categorical}
    - {name: valid_from, type: time, type_params: {time_granularity: day, validity_params: {is_start: true}}}
    - {name: valid_to, type: time, type_params: {time_granularity: day, validity_params: {is_end: true}}}
---
metric:
  name: median_order
  type: simple
  type_params: {expr: amount, metric_aggregation_params: {semantic_model: orders, agg: median}}
---
metric:
  name: median_to_date
  type: cumulative
  type_params: {cumulative_type_params: {metric: {name: median_order}}}
---
metric:
  name: median_to_date_at_end
  type: cumulative
  type_params: {cumulative_type_params: {metric: {name: median_order}, period_agg: last}}
---
metric:
  name: median_last_10_days
  type: cumulative
  type_params: {cumulative_type_params: {metric: {name: median_order}, window: 10 days}}
---
metric:
  name: median_month_to_date
  type: cumulative
  type_params: {cumulative_type_params: {metric: {name: median_order}, grain_to_date: month}}
"""

_DAY = "{{ TimeDimension('metric_time', 'day') }}"
_MONTH = "{{ TimeDimension('metric_time', 'month') }}"
_SHOP = "order__shop"
_SHOP_FILTER = "{{ Dimension('order__shop') }}"
_LARGE_CUSTOMER = "{{ Metric('median_order', group_by=['customer']) }} > 10"
_BY_MONTH = TimeDimensionParameter("metric_time", "month")


@pytest.fixture(scope="module")
def engine(
    sql_client: SqlClient, create_source_tables: None, ehat_test_configuration: EhatTestConfiguration
) -> Iterator[EhatEngine]:
    """An engine for the manifest above, with its own tables."""
    schema = ehat_test_configuration.ehat_source_schema
    orders = f"{schema}.{_ORDERS_TABLE}"
    segments = f"{schema}.{_SEGMENTS_TABLE}"
    for table, columns, rows in (
        (orders, "order_id INT, shop VARCHAR, customer_id VARCHAR, amount INT, ordered_at TIMESTAMP", _ORDER_ROWS),
        (segments, "customer_id VARCHAR, segment VARCHAR, valid_from TIMESTAMP, valid_to TIMESTAMP", _SEGMENT_ROWS),
    ):
        sql_client.execute(f"DROP TABLE IF EXISTS {table}")
        sql_client.execute(f"CREATE TABLE {table} ({columns})")
        sql_client.execute(f"INSERT INTO {table} VALUES {rows}")

    contents = (
        _MANIFEST_YAML.replace("$schema", schema)
        .replace("$orders", _ORDERS_TABLE)
        .replace("$segments", _SEGMENTS_TABLE)
    )
    manifest = parse_yaml_files_to_validation_ready_semantic_manifest(
        [YamlConfigFile(filepath="orders.yaml", contents=contents)]
    ).semantic_manifest
    yield EhatEngineTestFixture.from_parameters(sql_client, manifest).ehat_engine

    for table in (orders, segments):
        sql_client.execute(f"DROP TABLE {table}")


def _check_rows(
    engine: EhatEngine,
    metric_name: str,
    period: TimeDimensionParameter,
    group_names: Sequence[str] = (),
    where_constraints: Sequence[str] = (),
    bounds: Optional[tuple[str, str]] = None,
    first_days_only: bool = True,
) -> None:
    """Check that optimized SQL returns the rows of unoptimized SQL, and whether it joins orders to all days."""
    results = []
    sql = ""
    for sql_level, dataflow_optimizations in (
        (SqlOptimizationLevel.O0, frozenset[DataflowPlanOptimization]()),
        (SqlOptimizationLevel.O5, DataflowPlanOptimization.all_optimizations()),
    ):
        request = EhatQueryRequest.create(
            metric_names=(metric_name,),
            group_by=(period, *(DimensionOrEntityParameter(name) for name in group_names)),
            where_constraints=where_constraints,
            time_constraint_start=datetime.datetime.fromisoformat(bounds[0]) if bounds else None,
            time_constraint_end=datetime.datetime.fromisoformat(bounds[1]) if bounds else None,
            sql_optimization_level=sql_level,
            dataflow_plan_optimizations=dataflow_optimizations,
        )
        table = engine.query(request).result_df
        if table is None or not table.rows:
            pytest.fail("No rows")
        results.append(sorted(table.rows, key=str))
        sql = engine.explain(request).sql_statement.sql
    if results[0] != results[1]:
        pytest.fail(f"Expected {results[0]}, got {results[1]} from:\n{sql}")
    if "subq_" in sql:
        pytest.fail(f"An optimizer failed, as the steps don't have readable names:\n{sql}")
    if ("row_time" in sql) is not first_days_only:
        pytest.fail(f"Expected {first_days_only=} in:\n{sql}")


@pytest.mark.parametrize("metric_name", ("median_to_date", "median_last_10_days", "median_month_to_date"))
@pytest.mark.parametrize("grain", ("week", "month", "quarter"))
def test_first_day_with_few_orders(engine: EhatEngine, metric_name: str, grain: str) -> None:
    """Groups without orders on the first day of a period have the value of a later day."""
    period = TimeDimensionParameter("metric_time", grain)
    for group_names, where_constraints, bounds in (
        ((), (), None),
        ((_SHOP,), (), None),
        # January 20 is the first day of its month and quarter that is in the query, and orders before it still count.
        ((_SHOP,), (f"{_DAY} >= '2020-01-20' AND {_MONTH} < '2020-03-01'",), None),
        ((_SHOP,), (), ("2020-01-20", "2020-05-31")),
        # An order of a customer that is left out doesn't make its day the first one.
        ((), (_LARGE_CUSTOMER,), None),
        ((_SHOP,), (_LARGE_CUSTOMER,), None),
    ):
        _check_rows(engine, metric_name, period, group_names, where_constraints, bounds)


def test_entity_with_the_name_of_an_added_column(engine: EhatEngine) -> None:
    """An entity can have the name that describes the column for days without rows."""
    _check_rows(engine, "median_to_date", _BY_MONTH, ("has_no_rows",))
    sql = engine.explain(
        EhatQueryRequest.create(metric_names=("median_to_date",), group_by_names=("metric_time__month", "has_no_rows"))
    ).sql_statement.sql
    if "IS NULL AS _has_no_rows" not in sql:
        pytest.fail(f"Expected a column that can't have the name of an entity in:\n{sql}")


def test_first_day_has_expected_values(engine: EhatEngine) -> None:
    """The value of a month is that of its first day with orders in the last 10 days, calculated here by hand."""
    result = engine.query(
        EhatQueryRequest.create(
            metric_names=("median_last_10_days",),
            group_by_names=("metric_time__month", _SHOP),
            order_by_names=("metric_time__month",),
            where_constraints=("{{ Dimension('order__shop') }} = 'south'",),
        )
    ).result_df
    expected = (
        (datetime.datetime(2020, 1, 1), "south", 3),
        (datetime.datetime(2020, 2, 1), "south", 55),
        (datetime.datetime(2020, 3, 1), "south", 4),
        (datetime.datetime(2020, 5, 1), "south", 40),
    )
    if result is None or result.rows != expected:
        pytest.fail(f"Expected {expected}, got {result and result.rows}")


@pytest.mark.parametrize(
    "metric_name, period, group_names, where_constraints",
    (
        # The last value of each period is needed.
        pytest.param("median_to_date_at_end", _BY_MONTH, (_SHOP,), (), id="last_value"),
        # The customer 'big' is first in the segment 'later' on a day without orders.
        pytest.param("median_to_date", _BY_MONTH, ("customer__segment",), (), id="segment_of_reported_day"),
        # The shop 'east' has its order between the two days.
        pytest.param(
            "median_to_date", _BY_MONTH, (_SHOP,), (f"{_DAY} = '2020-02-15' OR {_DAY} = '2020-02-20'",), id="two_days"
        ),
        # The filter can't be applied to the calendar, as that has no shops.
        pytest.param(
            "median_to_date", _BY_MONTH, (_SHOP,), (f"{_DAY} > '2020-02-20' AND {_SHOP_FILTER} = 'south'",), id="mixed"
        ),
        # Each day is a period of its own if the day is also in the query by another name.
        pytest.param(
            "median_to_date",
            _BY_MONTH,
            (_SHOP,),
            ("{{ TimeDimension('order__ordered_at', 'day') }} > '2020-02-20'",),
            id="two_names",
        ),
    ),
)
def test_all_days_are_needed(
    engine: EhatEngine,
    metric_name: str,
    period: TimeDimensionParameter,
    group_names: Sequence[str],
    where_constraints: Sequence[str],
) -> None:
    """All days are joined if the first day with a value isn't certain to be the first day of the period or an order."""
    _check_rows(engine, metric_name, period, group_names, where_constraints, first_days_only=False)
