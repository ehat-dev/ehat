"""Result checks for metrics that a query measures by another time dimension, e.g. revenue by `shipped_at`."""

from __future__ import annotations

import datetime
import itertools
import logging
import string
from collections.abc import Iterator, Sequence
from decimal import Decimal
from typing import Optional, TypedDict, Unpack

import pytest
from ehat_semantics.errors.error_classes import InvalidQueryException
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from ehat_semantics.protocols.query_parameter import GroupByQueryParameter
from ehat_semantics.specs.query_param_implementations import (
    InputOrderByParameter,
    MetricParameter,
    OrderByParameter,
    TimeDimensionParameter,
)

from ehat.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest, OutputColumnOrderMode
from ehat.protocols.sql_client import SqlClient
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from ehat_semantic_interfaces.parsing.dir_to_model import parse_yaml_files_to_validation_ready_semantic_manifest
from ehat_semantic_interfaces.parsing.objects import YamlConfigFile
from ehat_semantic_interfaces.references import MetricReference
from ehat_semantic_interfaces.type_enums.date_part import DatePart
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture
from tests_ehat.fixtures.setup_fixtures import EhatTestConfiguration

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.duckdb_only

_Row = tuple[object, ...]


class _QueryOptions(TypedDict, total=False):
    """Options to pass to `EhatQueryRequest.create`."""

    group_by_names: Optional[Sequence[str]]
    group_by: Sequence[GroupByQueryParameter]
    order_by: Sequence[OrderByParameter]
    where_constraints: Sequence[str]
    time_constraint_start: datetime.datetime
    time_constraint_end: datetime.datetime


_ORDERS_TABLE = "eh_test_time_dimension_override_orders"
_VISITS_TABLE = "eh_test_time_dimension_override_visits"

# Orders 1, 2 and 4 ship or are refunded in another month than they were ordered. Order 3 never ships.
#                      Ordered   Shipped   Refunded
#   January   revenue  300       100
#             refunds   10                 -
#   February  revenue  450       200
#             refunds   40                 10
#   March     revenue   30       430
#             refunds    5                 45
_ORDER_ROWS = """
    (1, 'a', 'web',   100, TIMESTAMP '2020-01-05', TIMESTAMP '2020-01-10', TIMESTAMP '2020-02-03', 10),
    (2, 'b', 'store', 200, TIMESTAMP '2020-01-20', TIMESTAMP '2020-02-02', NULL, NULL),
    (3, 'a', 'web',    50, TIMESTAMP '2020-02-10', NULL, NULL, NULL),
    (4, 'b', 'web',   400, TIMESTAMP '2020-02-25', TIMESTAMP '2020-03-01', TIMESTAMP '2020-03-20', 40),
    (5, 'c', 'store',  30, TIMESTAMP '2020-03-15', TIMESTAMP '2020-03-16', TIMESTAMP '2020-03-28', 5)
"""
_VISIT_ROWS = """
    ('a', TIMESTAMP '2020-01-04'), ('b', TIMESTAMP '2020-01-19'), ('c', TIMESTAMP '2020-03-14')
"""

_MANIFEST_YAML = """
project_configuration:
  time_spines:
    - node_relation: {schema_name: $schema, alias: mf_time_spine}
      primary_column: {name: ds, time_granularity: day}
      custom_granularities: [{name: fiscal_quarter}]
---
semantic_model:
  name: orders
  node_relation: {schema_name: $schema, alias: $orders}
  defaults: {agg_time_dimension: ordered_at}
  entities:
    - {name: order, type: primary, expr: order_id}
    - {name: customer, type: foreign, expr: customer_id}
  dimensions:
    - {name: channel, type: categorical}
    - {name: ordered_at, type: time, type_params: {time_granularity: day}}
    - {name: shipped_at, type: time, type_params: {time_granularity: day}}
    - {name: refunded_at, type: time, type_params: {time_granularity: day}}
    - {name: shipped_month, type: time, expr: "DATE_TRUNC('month', shipped_at)", type_params: {time_granularity: month}}
---
semantic_model:
  name: visits
  node_relation: {schema_name: $schema, alias: $visits}
  defaults: {agg_time_dimension: visited_at}
  primary_entity: visit
  entities:
    - {name: customer, type: foreign, expr: customer_id}
  dimensions:
    - {name: visited_at, type: time, type_params: {time_granularity: day}}
---
metric:
  name: revenue
  type: simple
  type_params: {expr: amount, metric_aggregation_params: {semantic_model: orders, agg: sum}}
---
metric:
  name: refunds
  type: simple
  type_params: {expr: refund_amount, metric_aggregation_params: {semantic_model: orders, agg: sum}}
---
metric:
  name: visits
  type: simple
  type_params: {expr: "1", metric_aggregation_params: {semantic_model: visits, agg: sum}}
---
metric:
  name: shipments
  type: simple
  type_params:
    expr: "1"
    metric_aggregation_params: {semantic_model: orders, agg: sum, agg_time_dimension: shipped_at}
---
metric:
  name: orders_every_day
  type: simple
  type_params:
    expr: "1"
    join_to_timespine: true
    fill_nulls_with: 0
    metric_aggregation_params: {semantic_model: orders, agg: sum}
---
metric:
  name: revenue_since_february
  type: simple
  type_params: {expr: amount, metric_aggregation_params: {semantic_model: orders, agg: sum}}
  filter: "{{ TimeDimension('metric_time', 'day') }} >= '2020-02-01'"
---
metric:
  name: revenue_in_first_month
  type: simple
  type_params: {expr: amount, metric_aggregation_params: {semantic_model: orders, agg: sum}}
  filter: "{{ TimeDimension('metric_time') }} <= '2020-02-01'"
---
metric:
  name: last_order_amount
  type: simple
  type_params:
    expr: amount
    metric_aggregation_params:
      semantic_model: orders
      agg: sum
      non_additive_dimension: {name: ordered_at, window_choice: max, window_groupings: [customer]}
---
metric:
  name: first_order_amount
  type: simple
  type_params:
    expr: amount
    metric_aggregation_params:
      semantic_model: orders
      agg: sum
      non_additive_dimension: {name: ordered_at, window_choice: min}
---
metric:
  name: net_revenue
  type: derived
  type_params: {expr: "COALESCE(revenue, 0) - COALESCE(refunds, 0)", metrics: [{name: revenue}, {name: refunds}]}
---
metric:
  name: refund_rate
  type: ratio
  type_params: {numerator: {name: refunds}, denominator: {name: revenue}}
---
metric:
  name: revenue_per_visit
  type: ratio
  type_params: {numerator: {name: revenue}, denominator: {name: visits}}
---
metric:
  name: revenue_to_date
  type: cumulative
  type_params: {cumulative_type_params: {metric: {name: revenue}}}
---
metric:
  name: revenue_month_to_date
  type: cumulative
  type_params: {cumulative_type_params: {metric: {name: revenue}, grain_to_date: month}}
---
metric:
  name: revenue_last_20_days
  type: cumulative
  type_params: {cumulative_type_params: {metric: {name: revenue}, window: 20 days}}
---
metric:
  name: revenue_growth
  type: derived
  type_params:
    expr: revenue - revenue_last_month
    metrics:
      - name: revenue
      - {name: revenue, offset_window: 1 month, alias: revenue_last_month}
---
metric:
  name: revenue_since_month_start
  type: derived
  type_params:
    expr: revenue - revenue_at_month_start
    metrics:
      - name: revenue
      - {name: revenue, offset_to_grain: month, alias: revenue_at_month_start}
---
metric:
  name: net_revenue_last_month
  type: derived
  type_params: {expr: net_revenue, metrics: [{name: net_revenue, offset_window: 1 month}]}
---
metric:
  name: visit_to_order_rate
  type: conversion
  type_params:
    conversion_type_params:
      entity: customer
      calculation: conversion_rate
      base_metric: {name: visits}
      conversion_metric: {name: revenue}
---
metric:
  name: double_conversion_rate
  type: derived
  type_params: {expr: 2 * visit_to_order_rate, metrics: [{name: visit_to_order_rate}]}
"""


def _create_manifest(schema: str) -> PydanticSemanticManifest:
    contents = string.Template(_MANIFEST_YAML).substitute(schema=schema, orders=_ORDERS_TABLE, visits=_VISITS_TABLE)
    return parse_yaml_files_to_validation_ready_semantic_manifest(
        [YamlConfigFile(filepath="orders.yaml", contents=contents)]
    ).semantic_manifest


@pytest.fixture(scope="module")
def engine(
    sql_client: SqlClient, create_source_tables: None, ehat_test_configuration: EhatTestConfiguration
) -> Iterator[EhatEngine]:
    """An engine for the manifest above, with its own tables."""
    schema = ehat_test_configuration.ehat_source_schema
    orders = f"{schema}.{_ORDERS_TABLE}"
    visits = f"{schema}.{_VISITS_TABLE}"
    for table in (orders, visits):
        sql_client.execute(f"DROP TABLE IF EXISTS {table}")
    sql_client.execute(
        f"CREATE TABLE {orders} (order_id INT, customer_id VARCHAR, channel VARCHAR, amount INT, "
        "ordered_at TIMESTAMP, shipped_at TIMESTAMP, refunded_at TIMESTAMP, refund_amount INT)"
    )
    sql_client.execute(f"INSERT INTO {orders} VALUES {_ORDER_ROWS}")
    sql_client.execute(f"CREATE TABLE {visits} (customer_id VARCHAR, visited_at TIMESTAMP)")
    sql_client.execute(f"INSERT INTO {visits} VALUES {_VISIT_ROWS}")

    yield EhatEngineTestFixture.from_parameters(sql_client, _create_manifest(schema)).ehat_engine

    for table in (orders, visits):
        sql_client.execute(f"DROP TABLE {table}")


def _metric(name: str, time_dimension: Optional[str] = None, alias: Optional[str] = None) -> MetricParameter:
    return MetricParameter(name=name, time_dimension=time_dimension, alias=alias)


def _day(month: int, day: int) -> datetime.datetime:
    return datetime.datetime(2020, month, day)


_JAN, _FEB, _MAR, _APR = _day(1, 1), _day(2, 1), _day(3, 1), _day(4, 1)
_SHIPPED_REVENUE = _metric("revenue", "shipped_at")
_REFUNDED_REFUNDS = _metric("refunds", "refunded_at")


def _check_rows(
    engine: EhatEngine,
    expected_rows: Sequence[_Row],
    metrics: Sequence[MetricParameter],
    ordered: bool = False,
    **query_options: Unpack[_QueryOptions],
) -> None:
    """Check the rows without and with SQL and dataflow plan optimizers. Columns are in the order of the request.

    The rows are by `metric_time__month` unless `group_by_names` is set.
    """
    options: _QueryOptions = {"group_by_names": ("metric_time__month",), **query_options}
    for sql_level, dataflow_optimizations in itertools.product(
        (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5),
        (frozenset[DataflowPlanOptimization](), DataflowPlanOptimization.all_optimizations()),
    ):
        result = engine.query(
            EhatQueryRequest.create(
                metrics=metrics,
                sql_optimization_level=sql_level,
                dataflow_plan_optimizations=dataflow_optimizations,
                output_column_order_mode=OutputColumnOrderMode.INPUT_ORDER,
                **options,
            )
        ).result_df
        if result is None:
            pytest.fail("The query did not return a table.")
        rows = [
            tuple(round(float(str(value)), 6) if type(value) in (int, float, Decimal) else value for value in row)
            for row in result.rows
        ]
        if (rows if ordered else sorted(rows, key=str)) != (
            list(expected_rows) if ordered else sorted(expected_rows, key=str)
        ):
            pytest.fail(f"With {sql_level} and {dataflow_optimizations}, expected {expected_rows}, got {rows}")


def test_revenue_by_ship_date_and_refunds_by_refund_date(engine: EhatEngine) -> None:
    """The main case: one `metric_time__month`, and a different date for each metric."""
    _check_rows(
        engine,
        metrics=(_SHIPPED_REVENUE, _REFUNDED_REFUNDS),
        expected_rows=((_JAN, 100, None), (_FEB, 200, 10), (_MAR, 430, 45), (None, 50, None)),
    )
    # Each month is different by the default date.
    _check_rows(
        engine,
        metrics=(_metric("revenue"), _metric("refunds")),
        expected_rows=((_JAN, 300, 10), (_FEB, 450, 40), (_MAR, 30, 5)),
    )


def test_same_date_by_request_and_by_definition(engine: EhatEngine) -> None:
    """`shipments` are always by `shipped_at`, and revenue is in this query."""
    _check_rows(
        engine,
        metrics=(_SHIPPED_REVENUE, _metric("shipments")),
        expected_rows=((_JAN, 100, 1), (_FEB, 200, 1), (_MAR, 430, 2), (None, 50, 1)),
    )


def test_same_metric_by_several_dates(engine: EhatEngine) -> None:
    """Each request of the metric is its own column."""
    _check_rows(
        engine,
        metrics=(
            _metric("revenue"),
            _metric("revenue", "shipped_at", alias="shipped_revenue"),
            _metric("revenue", "refunded_at", alias="refunded_revenue"),
        ),
        expected_rows=(
            (_JAN, 300, 100, None),
            (_FEB, 450, 200, 100),
            (_MAR, 30, 430, 430),
            (None, None, 50, 250),
        ),
    )
    _check_rows(
        engine,
        metrics=(
            _metric("net_revenue"),
            _metric("net_revenue", "shipped_at", alias="shipped_net_revenue"),
            _metric("revenue", "refunded_at"),
        ),
        expected_rows=((_JAN, 290, 90, None), (_FEB, 410, 200, 100), (_MAR, 25, 385, 430), (None, None, 50, 250)),
    )
    _check_rows(
        engine,
        metrics=(
            _metric("revenue_to_date"),
            _metric("revenue_to_date", "shipped_at", alias="shipped_to_date"),
            _metric("revenue_to_date", "refunded_at", alias="refunded_to_date"),
        ),
        group_by_names=("metric_time__day",),
        time_constraint_start=_FEB,
        time_constraint_end=_day(2, 3),
        expected_rows=((_FEB, 300, 100, None), (_day(2, 2), 300, 300, None), (_day(2, 3), 300, 300, 100)),
    )


@pytest.mark.parametrize(
    "metrics, query_options, expected_rows",
    (
        # Orders 3 and 4 were ordered in February. Order 2 was shipped in it.
        (
            (_SHIPPED_REVENUE, _REFUNDED_REFUNDS),
            {"time_constraint_start": _FEB, "time_constraint_end": _day(2, 29)},
            ((_FEB, 200, 10),),
        ),
        (
            (_SHIPPED_REVENUE, _REFUNDED_REFUNDS),
            {"where_constraints": ("{{ TimeDimension('metric_time', 'day') }} >= '2020-03-02'",)},
            ((_MAR, 30, 45),),
        ),
        (
            (_SHIPPED_REVENUE,),
            {"group_by_names": (), "time_constraint_start": _FEB, "time_constraint_end": _MAR},
            ((600,),),
        ),
        ((_metric("revenue_since_february", "shipped_at"),), {}, ((_FEB, 200), (_MAR, 430))),
        # The filter has no grain, so it compares days by `shipped_at` and months by `shipped_month`.
        ((_metric("revenue_in_first_month", "shipped_at"),), {}, ((_JAN, 100),)),
        ((_metric("revenue_in_first_month", "shipped_month"),), {}, ((_JAN, 100), (_FEB, 200))),
        ((_metric("revenue_in_first_month"),), {}, ((_JAN, 300),)),
    ),
)
def test_metric_time_filter(
    engine: EhatEngine,
    metrics: Sequence[MetricParameter],
    query_options: _QueryOptions,
    expected_rows: Sequence[_Row],
) -> None:
    """Time constraints and `metric_time` filters use the date of each metric."""
    _check_rows(engine, metrics=metrics, expected_rows=expected_rows, **query_options)


def test_date_part(engine: EhatEngine) -> None:
    """Revenue by the month number of `shipped_at`."""
    _check_rows(
        engine,
        metrics=(_SHIPPED_REVENUE,),
        group_by_names=None,
        group_by=(TimeDimensionParameter("metric_time", date_part=DatePart.MONTH),),
        expected_rows=((1, 100), (2, 200), (3, 430), (None, 50)),
    )


def test_order_by(engine: EhatEngine) -> None:
    """Order by `metric_time` and by the metric itself."""
    march_31 = _day(3, 31)
    rows = ((_MAR, 430), (_FEB, 200), (_JAN, 100))
    order_by_items: tuple[InputOrderByParameter, ...] = (
        TimeDimensionParameter("metric_time", grain="month"),
        _SHIPPED_REVENUE,
        _metric("revenue"),
    )
    for order_by in order_by_items:
        _check_rows(
            engine,
            metrics=(_SHIPPED_REVENUE,),
            expected_rows=rows,
            ordered=True,
            order_by=(OrderByParameter(order_by, descending=True),),
            time_constraint_start=_JAN,
            time_constraint_end=march_31,
        )

    # With both in the query, each order-by has its own column.
    both = (_metric("revenue"), _metric("revenue", "shipped_at", alias="shipped_revenue"))
    january, february, march = (_JAN, 300, 100), (_FEB, 450, 200), (_MAR, 30, 430)
    for order_by, expected_rows in (
        (_metric("revenue"), (february, january, march)),
        (_SHIPPED_REVENUE, (march, february, january)),
    ):
        _check_rows(
            engine,
            metrics=both,
            expected_rows=expected_rows,
            ordered=True,
            order_by=(OrderByParameter(order_by, descending=True),),
            time_constraint_start=_JAN,
            time_constraint_end=march_31,
        )
    with pytest.raises(InvalidQueryException, match="does not match exactly one of the query items"):
        engine.explain(
            EhatQueryRequest.create(metrics=both, order_by=(OrderByParameter(_metric("revenue", "refunded_at")),))
        )


@pytest.mark.parametrize(
    "group_by, expected_rows",
    (
        (
            ("metric_time__day",),
            ((_day(1, 10), 100), (_day(2, 2), 200), (_day(3, 1), 400), (_day(3, 16), 30), (None, 50)),
        ),
        (("metric_time__year",), ((_JAN, 730), (None, 50))),
        (("metric_time__fiscal_quarter",), (("FQ4 2020", 100), ("FQ1 2021", 630), (None, 50))),
        # The dates' own names keep working.
        (
            ("metric_time__month", "order__shipped_at__month"),
            ((_JAN, _JAN, 100), (_FEB, _FEB, 200), (_MAR, _MAR, 430), (None, None, 50)),
        ),
        (
            ("metric_time__month", "order__ordered_at__month"),
            ((_JAN, _JAN, 100), (_FEB, _JAN, 200), (_MAR, _FEB, 400), (_MAR, _MAR, 30), (None, _FEB, 50)),
        ),
        (("order__ordered_at__month",), ((_JAN, 300), (_FEB, 450), (_MAR, 30))),
        ((), ((780,),)),
    ),
)
def test_group_by(engine: EhatEngine, group_by: Sequence[str], expected_rows: Sequence[_Row]) -> None:
    """Revenue by `shipped_at` at each kind of grain, and next to the dates' own names."""
    _check_rows(engine, metrics=(_SHIPPED_REVENUE,), group_by_names=group_by, expected_rows=expected_rows)


@pytest.mark.parametrize(
    "metric_name, group_by, first_day, last_day, expected_rows",
    (
        # Order 2 was ordered on January 20 and shipped on February 2.
        ("revenue_to_date", "metric_time__day", _FEB, _day(2, 2), ((_FEB, 100), (_day(2, 2), 300))),
        (
            "revenue_month_to_date",
            "metric_time__day",
            _day(3, 15),
            _day(3, 16),
            ((_day(3, 15), 400), (_day(3, 16), 430)),
        ),
        # January 10 is just inside of the window of January 29.
        ("revenue_last_20_days", "metric_time__day", _day(1, 29), _day(1, 30), ((_day(1, 29), 100),)),
        ("revenue_growth", "metric_time__month", _FEB, _day(3, 31), ((_FEB, 100), (_MAR, 230))),
        (
            "revenue_since_month_start",
            "metric_time__day",
            _day(3, 15),
            _day(3, 16),
            ((_day(3, 15), None), (_day(3, 16), -370)),
        ),
        # 100 - 10 in January, 200 in February, and 430 - 45 in March. Refunds are by `shipped_at` too.
        ("net_revenue", "metric_time__month", _JAN, _day(3, 31), ((_JAN, 90), (_FEB, 200), (_MAR, 385))),
        ("net_revenue_last_month", "metric_time__month", _FEB, _day(4, 30), ((_FEB, 90), (_MAR, 200), (_APR, 385))),
        ("refund_rate", "metric_time__month", _JAN, _day(3, 31), ((_JAN, 0.1), (_FEB, None), (_MAR, 0.104651))),
        (
            "orders_every_day",
            "metric_time__day",
            _day(3, 15),
            _day(3, 17),
            ((_day(3, 15), 0), (_day(3, 16), 1), (_day(3, 17), 0)),
        ),
        # By `shipped_at`, order 1 is the only one of customer 'a' in 2020, though order 3 was ordered later.
        ("last_order_amount", "metric_time__year", _JAN, _day(12, 31), ((_JAN, 530),)),
    ),
)
def test_metric_type(
    engine: EhatEngine,
    metric_name: str,
    group_by: str,
    first_day: datetime.datetime,
    last_day: datetime.datetime,
    expected_rows: Sequence[_Row],
) -> None:
    """Cumulative windows, offsets, time spine joins, and the inputs of other metrics follow `shipped_at`."""
    _check_rows(
        engine,
        metrics=(_metric(metric_name, "shipped_at"),),
        group_by_names=(group_by,),
        time_constraint_start=first_day,
        time_constraint_end=last_day,
        expected_rows=expected_rows,
    )


def test_running_total_by_another_date(engine: EhatEngine) -> None:
    """The running total is by `shipped_at`, and the default date is like any other dimension."""
    _check_rows(
        engine,
        metrics=(_metric("revenue_to_date", "shipped_at"),),
        group_by_names=("metric_time__day", "order__ordered_at__month"),
        time_constraint_start=_day(2, 29),
        time_constraint_end=_MAR,
        expected_rows=((_day(2, 29), _JAN, 300), (_MAR, _JAN, 300), (_MAR, _FEB, 400)),
    )
    _check_rows(
        engine,
        metrics=(_metric("revenue_to_date", "shipped_at"),),
        group_by_names=("order__shipped_at__day",),
        time_constraint_start=_FEB,
        time_constraint_end=_day(2, 3),
        # This selects the days to show. The total still has the orders shipped before them.
        where_constraints=("{{ TimeDimension('order__shipped_at', 'day') }} >= '2020-02-02'",),
        expected_rows=((_day(2, 2), 300), (_day(2, 3), 300)),
    )
    # The default date selects the orders to add up.
    _check_rows(
        engine,
        metrics=(_metric("revenue_to_date", "shipped_at"),),
        group_by_names=("metric_time__day",),
        time_constraint_start=_day(2, 2),
        time_constraint_end=_day(2, 3),
        where_constraints=("{{ TimeDimension('order__ordered_at', 'day') }} >= '2020-01-20'",),
        expected_rows=((_day(2, 2), 200), (_day(2, 3), 200)),
    )


def test_coarser_time_dimension(engine: EhatEngine) -> None:
    """`shipped_month` has months only, so `metric_time` is by month for the whole query."""
    # The first order is still the first by day. Order 2 was ordered in the same month.
    _check_rows(
        engine,
        metrics=(_metric("first_order_amount", "shipped_month"),),
        group_by_names=(),
        expected_rows=((100,),),
    )
    _check_rows(
        engine,
        metrics=(_metric("revenue", "shipped_month"), _REFUNDED_REFUNDS),
        group_by_names=("metric_time",),
        expected_rows=((_JAN, 100, None), (_FEB, 200, 10), (_MAR, 430, 45), (None, 50, None)),
    )
    for metrics in ((_metric("revenue", "shipped_month"),), (_metric("revenue", "shipped_month"), _REFUNDED_REFUNDS)):
        with pytest.raises(InvalidQueryException, match="metric_time__day"):
            engine.explain(EhatQueryRequest.create(metrics=metrics, group_by_names=("metric_time__day",)))


def test_common_group_by_items() -> None:
    """Metrics with different time dimensions share the items that each of them has."""
    metric_lookup = SemanticManifestLookup(_create_manifest(schema="any_schema")).metric_lookup

    def _metric_time_names(*time_dimensions: Optional[str]) -> set[str]:
        items = metric_lookup.get_common_group_by_items(
            MetricReference("revenue", time_dimension=time_dimension) for time_dimension in time_dimensions
        )
        names = {spec.dunder_name for spec in items.specs}
        if "order__channel" not in names:
            pytest.fail(f"A dimension that all of them have is missing in {names}")
        return {name for name in names if name.startswith("metric_time__")}

    by_day = _metric_time_names(None)
    by_month = _metric_time_names("shipped_month")
    if "metric_time__day" not in by_day or not by_month < by_day or "metric_time__day" in by_month:
        pytest.fail(f"Expected fewer names by month than by day, got {by_month} and {by_day}")
    # Two time dimensions with the same grain, and then ones with different grains.
    for time_dimensions, expected_names in (
        (("shipped_at", "refunded_at"), by_day),
        ((None, "shipped_at", "refunded_at"), by_day),
        (("shipped_at", "shipped_month", None), by_month),
    ):
        names = _metric_time_names(*time_dimensions)
        if names != expected_names:
            pytest.fail(f"For {time_dimensions}, expected {expected_names}, got {names}")


@pytest.mark.parametrize(
    "metrics, expected_message",
    (
        (
            (_metric("revenue", "shiped_at"),),
            r"(?s)'shiped_at' can't be used.*'orders'.*'revenue'.*Suggestions:\s+\['shipped_at'",
        ),
        ((_metric("revenue", "channel"),), r"'channel' can't be used.*'orders'.*'revenue'"),
        # `visits` is the input without a `shipped_at`.
        (
            (_metric("revenue_per_visit", "shipped_at"),),
            r"'shipped_at' can't be used.*'visits', where the metric 'visits'",
        ),
        (
            (_metric("visit_to_order_rate", "shipped_at"),),
            r"'shipped_at' can't be used because 'visit_to_order_rate' is a conversion metric",
        ),
        (
            (_metric("double_conversion_rate", "shipped_at"),),
            r"'shipped_at' can't be used because 'visit_to_order_rate' is a conversion metric",
        ),
        # Both columns would be called `revenue`.
        ((_metric("revenue"), _SHIPPED_REVENUE), r"duplicate output column names: \('revenue',\)"),
        ((_SHIPPED_REVENUE, _metric("revenue", "refunded_at")), r"duplicate output column names: \('revenue',\)"),
    ),
)
def test_invalid_time_dimension(engine: EhatEngine, metrics: Sequence[MetricParameter], expected_message: str) -> None:
    """The query parser rejects the request."""
    with pytest.raises(InvalidQueryException, match=expected_message):
        engine.explain(EhatQueryRequest.create(metrics=metrics, group_by_names=("metric_time__month",)))
