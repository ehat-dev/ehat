"""Distinct counts and medians next to metrics of the same table with other filters, e.g. riders and electric trips."""

from __future__ import annotations

import datetime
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

_TRIPS_TABLE = "eh_test_filtered_inputs_trips"

# March 2 has no electric trips. The rider of the only trip on March 3 isn't known.
_TRIP_ROWS = """
    (1, 'ana', 'electric', true, 10, TIMESTAMP '2020-03-01'),
    (2, 'ana', 'electric', false, 20, TIMESTAMP '2020-03-01'),
    (3, 'ben', 'classic', true, 60, TIMESTAMP '2020-03-01'),
    (4, 'ben', 'classic', true, 5, TIMESTAMP '2020-03-02'),
    (5, NULL, 'electric', false, 7, TIMESTAMP '2020-03-03')
"""

_MANIFEST_YAML = """
project_configuration:
  time_spines:
    - node_relation: {schema_name: $schema, alias: mf_time_spine}
      primary_column: {name: ds, time_granularity: day}
---
semantic_model:
  name: trips
  node_relation: {schema_name: $schema, alias: $trips}
  defaults: {agg_time_dimension: trip_date}
  entities:
    - {name: trip, type: primary, expr: trip_id}
  dimensions:
    - {name: trip_date, type: time, type_params: {time_granularity: day}}
    - {name: bike_type, type: categorical}
    - {name: is_member, type: categorical}
---
metric:
  name: fares
  type: simple
  type_params: {expr: fare, metric_aggregation_params: {semantic_model: trips, agg: sum}}
---
metric:
  name: electric_fares
  type: simple
  filter: "{{ Dimension('trip__bike_type') }} = 'electric'"
  type_params: {expr: fare, metric_aggregation_params: {semantic_model: trips, agg: sum}}
---
metric:
  name: electric_member_fares
  type: simple
  filter:
    - "{{ Dimension('trip__is_member') }}"
    - "{{ Dimension('trip__bike_type') }} = 'electric'"
  type_params: {expr: fare, metric_aggregation_params: {semantic_model: trips, agg: sum}}
---
metric:
  name: riders
  type: simple
  type_params: {expr: rider_id, metric_aggregation_params: {semantic_model: trips, agg: count_distinct}}
---
metric:
  name: electric_riders
  type: simple
  filter: "{{ Dimension('trip__bike_type') }} = 'electric'"
  type_params: {expr: rider_id, metric_aggregation_params: {semantic_model: trips, agg: count_distinct}}
---
metric:
  name: riders_in_lower_case
  type: simple
  type_params: {expr: LOWER(rider_id), metric_aggregation_params: {semantic_model: trips, agg: count_distinct}}
---
metric:
  name: median_fare
  type: simple
  type_params: {expr: fare, metric_aggregation_params: {semantic_model: trips, agg: median}}
---
metric:
  name: electric_median_fare
  type: simple
  filter: "{{ Dimension('trip__bike_type') }} = 'electric'"
  type_params: {expr: fare, metric_aggregation_params: {semantic_model: trips, agg: median}}
---
metric:
  name: electric_member_median_fare
  type: simple
  filter:
    - "{{ Dimension('trip__is_member') }}"
    - "{{ Dimension('trip__bike_type') }} = 'electric'"
  type_params: {expr: fare, metric_aggregation_params: {semantic_model: trips, agg: median}}
---
metric:
  name: member_electric_median_trip
  type: simple
  filter:
    - "{{ Dimension('trip__bike_type') }} = 'electric'"
    - "{{ Dimension('trip__is_member') }}"
  type_params: {expr: trip_id, metric_aggregation_params: {semantic_model: trips, agg: median}}
"""


@pytest.fixture(scope="module")
def engine(
    sql_client: SqlClient, create_source_tables: None, ehat_test_configuration: EhatTestConfiguration
) -> Iterator[EhatEngine]:
    """An engine for the manifest above, with its own table."""
    schema = ehat_test_configuration.ehat_source_schema
    trips = f"{schema}.{_TRIPS_TABLE}"
    sql_client.execute(f"DROP TABLE IF EXISTS {trips}")
    sql_client.execute(
        f"CREATE TABLE {trips}"
        " (trip_id INT, rider_id VARCHAR, bike_type VARCHAR, is_member BOOLEAN, fare INT, trip_date TIMESTAMP)"
    )
    sql_client.execute(f"INSERT INTO {trips} VALUES {_TRIP_ROWS}")
    contents = _MANIFEST_YAML.replace("$schema", schema).replace("$trips", _TRIPS_TABLE)
    manifest = parse_yaml_files_to_validation_ready_semantic_manifest(
        [YamlConfigFile(filepath="trips.yaml", contents=contents)]
    ).semantic_manifest
    yield EhatEngineTestFixture.from_parameters(sql_client, manifest).ehat_engine

    sql_client.execute(f"DROP TABLE {trips}")


_MAR_1, _MAR_2, _MAR_3 = (datetime.datetime(2020, 3, day) for day in (1, 2, 3))


@pytest.mark.parametrize(
    ("metric_names", "rows_by_day", "total", "join_count"),
    (
        pytest.param(
            ("riders", "electric_fares"),
            ((_MAR_1, 2, 30), (_MAR_2, 1, None), (_MAR_3, 0, 7)),
            (2, 37),
            0,
            id="all riders",
        ),
        pytest.param(
            ("electric_riders", "electric_member_fares"),
            ((_MAR_1, 1, 10), (_MAR_3, 0, None)),
            (1, 10),
            0,
            id="the filter of the riders is in the other metric as well",
        ),
        # `COUNT(DISTINCT CASE ...)` would be 0 on March 2.
        pytest.param(
            ("fares", "electric_riders"),
            ((_MAR_1, 90, 1), (_MAR_2, 5, None), (_MAR_3, 7, 0)),
            (102, 1),
            1,
            id="only the riders have a filter",
        ),
        pytest.param(
            ("median_fare", "electric_fares"),
            ((_MAR_1, 20, 30), (_MAR_2, 5, None), (_MAR_3, 7, 7)),
            (10, 37),
            0,
            id="median of all fares",
        ),
        pytest.param(
            ("fares", "electric_median_fare"),
            ((_MAR_1, 90, 15), (_MAR_2, 5, None), (_MAR_3, 7, 7)),
            (102, 10),
            1,
            id="only the median has a filter",
        ),
        # Redshift can't calculate medians of different values in one SELECT. Only the order of the filters is different.
        pytest.param(
            ("electric_member_median_fare", "member_electric_median_trip"),
            ((_MAR_1, 10, 1),),
            (10, 1),
            1,
            id="two medians",
        ),
        # Calculating the distinct count in the same step isn't supported because of `LOWER`, but the fares still share one.
        pytest.param(
            ("electric_fares", "electric_member_fares", "riders_in_lower_case"),
            ((_MAR_1, 30, 10, 2), (_MAR_2, None, None, 1), (_MAR_3, 7, None, 0)),
            (37, 10, 2),
            1,
            id="expression that can't be merged",
        ),
    ),
)
def test_rows_and_joins(
    engine: EhatEngine,
    metric_names: Sequence[str],
    rows_by_day: Sequence[tuple[object, ...]],
    total: tuple[object, ...],
    join_count: int,
) -> None:
    """The rows are the same with and without optimizers, and metrics that fit in one step aren't joined."""
    for group_by_names, expected_rows in ((("metric_time__day",), rows_by_day), ((), (total,))):
        for sql_level, dataflow_optimizations in (
            (SqlOptimizationLevel.O0, frozenset[DataflowPlanOptimization]()),
            (SqlOptimizationLevel.O5, DataflowPlanOptimization.all_optimizations()),
        ):
            request = EhatQueryRequest.create(
                metric_names=metric_names,
                group_by_names=group_by_names,
                order_by_names=group_by_names,
                sql_optimization_level=sql_level,
                dataflow_plan_optimizations=dataflow_optimizations,
                output_column_order_mode=OutputColumnOrderMode.INPUT_ORDER,
            )
            result = engine.query(request).result_df
            if result is None or tuple(result.rows) != expected_rows:
                pytest.fail(f"With {sql_level}, expected {expected_rows}, got {result and result.rows}")

        sql = engine.explain(request).sql_statement.sql
        if sql.count(" JOIN") != join_count:
            pytest.fail(f"Expected {join_count} joins:\n{sql}")
