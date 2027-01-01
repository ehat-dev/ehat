"""Running totals with a dimension that changes over time, e.g. the segment that a customer is in."""

from __future__ import annotations

import datetime
import itertools
import logging
from collections.abc import Iterator, Sequence

import pytest
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration

from ehat.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest, OutputColumnOrderMode
from ehat.protocols.sql_client import SqlClient
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from ehat_semantic_interfaces.parsing.dir_to_model import parse_yaml_files_to_validation_ready_semantic_manifest
from ehat_semantic_interfaces.parsing.objects import YamlConfigFile
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.duckdb_only

_ORDERS_TABLE = "eh_test_running_total_orders"
_SEGMENTS_TABLE = "eh_test_running_total_segments"

# The customer is in the segment 'early' until March 1, and in 'later' from that day. An order is in the running total of
# each later day, and the day decides the segment. So on March 1, all 600 are in 'later'.
_ORDER_ROWS = "(1, 'b', 200, TIMESTAMP '2020-02-02'), (2, 'b', 400, TIMESTAMP '2020-03-01')"
_SEGMENT_ROWS = """
    ('b', 'early', TIMESTAMP '2019-01-01', TIMESTAMP '2020-03-01'),
    ('b', 'later', TIMESTAMP '2020-03-01', NULL)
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
  dimensions:
    - {name: ordered_at, type: time, type_params: {time_granularity: day}}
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
  name: revenue
  type: simple
  type_params: {expr: amount, metric_aggregation_params: {semantic_model: orders, agg: sum}}
---
metric:
  name: revenue_to_date
  type: cumulative
  type_params: {cumulative_type_params: {metric: {name: revenue}}}
---
metric:
  name: revenue_last_40_days
  type: cumulative
  type_params: {cumulative_type_params: {metric: {name: revenue}, window: 40 days}}
---
metric:
  name: filtered_revenue_to_date
  type: cumulative
  type_params:
    cumulative_type_params: {metric: {name: revenue, filter: "{{ Entity('customer') }} IS NOT NULL"}}
"""


@pytest.fixture(scope="module")
def engine(
    sql_client: SqlClient, create_source_tables: None, ehat_test_configuration: EhatTestConfiguration
) -> Iterator[EhatEngine]:
    """An engine for the manifest above, with its own tables."""
    schema = ehat_test_configuration.ehat_source_schema
    orders = f"{schema}.{_ORDERS_TABLE}"
    segments = f"{schema}.{_SEGMENTS_TABLE}"
    for table in (orders, segments):
        sql_client.execute(f"DROP TABLE IF EXISTS {table}")
    sql_client.execute(f"CREATE TABLE {orders} (order_id INT, customer_id VARCHAR, amount INT, ordered_at TIMESTAMP)")
    sql_client.execute(f"INSERT INTO {orders} VALUES {_ORDER_ROWS}")
    sql_client.execute(
        f"CREATE TABLE {segments} (customer_id VARCHAR, segment VARCHAR, valid_from TIMESTAMP, valid_to TIMESTAMP)"
    )
    sql_client.execute(f"INSERT INTO {segments} VALUES {_SEGMENT_ROWS}")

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


_FEB_29, _MAR_1, _MAR_2 = (datetime.datetime(2020, 2, 29) + datetime.timedelta(days=days) for days in range(3))


def _check_rows(
    engine: EhatEngine,
    metric_name: str,
    group_by_names: Sequence[str],
    where_constraints: Sequence[str],
    expected_rows: Sequence[tuple[object, ...]],
) -> None:
    """Check the rows from February 29 to March 2, without and with SQL and dataflow plan optimizers."""
    for sql_level, dataflow_optimizations in itertools.product(
        (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5),
        (frozenset[DataflowPlanOptimization](), DataflowPlanOptimization.all_optimizations()),
    ):
        result = engine.query(
            EhatQueryRequest.create(
                metric_names=(metric_name,),
                group_by_names=group_by_names,
                where_constraints=where_constraints,
                time_constraint_start=_FEB_29,
                time_constraint_end=_MAR_2,
                sql_optimization_level=sql_level,
                dataflow_plan_optimizations=dataflow_optimizations,
                output_column_order_mode=OutputColumnOrderMode.INPUT_ORDER,
            )
        ).result_df
        if result is None or sorted(result.rows, key=str) != sorted(expected_rows, key=str):
            pytest.fail(
                f"With {sql_level} and {dataflow_optimizations}, expected {expected_rows}, got {result and result.rows}"
            )


@pytest.mark.parametrize("metric_name", ("revenue_to_date", "revenue_last_40_days", "filtered_revenue_to_date"))
@pytest.mark.parametrize("date_name", ("metric_time__day", "order__ordered_at__day"))
def test_reported_day_decides_segment(engine: EhatEngine, metric_name: str, date_name: str) -> None:
    """The date's own name gives the same totals as `metric_time`."""
    _check_rows(
        engine,
        metric_name=metric_name,
        group_by_names=(date_name,),
        where_constraints=("{{ Dimension('customer__segment') }} = 'later'",),
        expected_rows=((_MAR_1, 600), (_MAR_2, 600)),
    )
    _check_rows(
        engine,
        metric_name=metric_name,
        group_by_names=(date_name, "customer__segment"),
        where_constraints=(),
        expected_rows=((_FEB_29, "early", 200), (_MAR_1, "later", 600), (_MAR_2, "later", 600)),
    )


def test_reported_day_decides_segment_with_coarser_metric_time(engine: EhatEngine) -> None:
    """`metric_time` is in the query by month only, so it can't be used to look up the segment of a day."""
    _check_rows(
        engine,
        metric_name="revenue_to_date",
        group_by_names=("metric_time__month", "order__ordered_at__day", "customer__segment"),
        where_constraints=(),
        expected_rows=(
            (datetime.datetime(2020, 2, 1), _FEB_29, "early", 200),
            (_MAR_1, _MAR_1, "later", 600),
            (_MAR_1, _MAR_2, "later", 600),
        ),
    )
