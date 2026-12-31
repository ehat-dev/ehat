from __future__ import annotations

import datetime
import logging
from typing import Mapping

import pytest
from _pytest.fixtures import FixtureRequest
from metricflow_semantics.filters.time_constraint import TimeRangeConstraint
from metricflow_semantics.specs.metric_spec import MetricSpec
from metricflow_semantics.specs.query_spec import MetricFlowQuerySpec
from metricflow_semantics.test_helpers.config_helpers import MetricFlowTestConfiguration
from metricflow_semantics.test_helpers.metric_time_dimension import MTD_SPEC_DAY

from metricflow.dataflow.builder.dataflow_plan_builder import DataflowPlanBuilder
from metricflow.dataflow.nodes.metric_time_transform import MetricTimeDimensionTransformNode
from metricflow.plan_conversion.to_sql_plan.dataflow_to_sql import DataflowToSqlPlanConverter
from metricflow.plan_conversion.to_sql_plan.dataflow_to_subquery import DataflowNodeToSqlSubqueryVisitor
from metricflow.protocols.sql_client import SqlClient
from metricflow.sql.render.big_query import BigQuerySqlExpressionRenderer
from metricflow.sql.render.clickhouse import ClickHouseSqlExpressionRenderer
from metricflow.sql.render.expr_renderer import SqlExpressionRenderer
from metricflow.sql.render.snowflake import SnowflakeSqlExpressionRenderer
from metricflow_semantic_interfaces.references import TimeDimensionReference
from metricflow_semantic_interfaces.type_enums import TimeGranularity
from tests_metricflow.fixtures.manifest_fixtures import MetricFlowEngineTestFixture, SemanticManifestSetup
from tests_metricflow.plan_conversion.test_dataflow_to_sql_plan import convert_and_check

logger = logging.getLogger(__name__)


@pytest.mark.parametrize(
    ("source_grain", "start_hour", "bounds"),
    (
        (TimeGranularity.DAY, 0, "'2024-02-28' AND '2024-02-29'"),
        (TimeGranularity.DAY, 6, "'2024-02-29' AND '2024-02-29'"),
        (TimeGranularity.HOUR, 6, "'2024-02-28 06:00:00' AND '2024-02-29 23:59:59'"),
    ),
)
def test_calendar_range_literals(source_grain: TimeGranularity, start_hour: int, bounds: str) -> None:
    """ClickHouse Date32 accepts date literals only. Subdaily buckets still need the final hour."""
    predicate = DataflowNodeToSqlSubqueryVisitor._make_time_range_comparison_expr(
        table_alias="spine",
        column_alias="bucket",
        source_granularity=source_grain,
        time_range_constraint=TimeRangeConstraint(
            start_time=datetime.datetime(2024, 2, 28, start_hour),
            end_time=datetime.datetime(2024, 2, 29, 23, 59, 59),
        ),
    )
    assert ClickHouseSqlExpressionRenderer().render_sql_expr(predicate).sql == f"spine.bucket BETWEEN {bounds}"


@pytest.mark.parametrize(
    ("renderer", "source_grain", "last_fraction"),
    (
        (BigQuerySqlExpressionRenderer(), TimeGranularity.MILLISECOND, "999"),
        (BigQuerySqlExpressionRenderer(), TimeGranularity.MICROSECOND, "999999"),
        (SnowflakeSqlExpressionRenderer(), TimeGranularity.NANOSECOND, "999999999"),
    ),
)
def test_subsecond_range_literals(
    renderer: SqlExpressionRenderer, source_grain: TimeGranularity, last_fraction: str
) -> None:
    """BigQuery must infer TIMESTAMP or DATETIME from the column without a conflicting cast."""
    predicate = DataflowNodeToSqlSubqueryVisitor._make_time_range_comparison_expr(
        table_alias="events",
        column_alias="ts",
        source_granularity=source_grain,
        time_range_constraint=TimeRangeConstraint(
            start_time=datetime.datetime(2024, 2, 29),
            end_time=datetime.datetime(2024, 2, 29, 23, 59, 59),
        ),
    )
    assert renderer.render_sql_expr(predicate).sql == (
        f"events.ts BETWEEN '2024-02-29 00:00:00' AND '2024-02-29 23:59:59.{last_fraction}'"
    )


@pytest.mark.duckdb_only
@pytest.mark.parametrize("source_grain", (TimeGranularity.MILLISECOND, TimeGranularity.MICROSECOND))
def test_subsecond_time_range(sql_client: SqlClient, source_grain: TimeGranularity) -> None:
    """Keep the exact lower bound and include the entire final second, stopping before midnight."""
    constraint = TimeRangeConstraint(
        start_time=datetime.datetime(2024, 2, 29, 10, 0, 0, 500000),
        end_time=datetime.datetime(2024, 2, 29, 23, 59, 59),
    )
    predicate = DataflowNodeToSqlSubqueryVisitor._make_time_range_comparison_expr(
        table_alias="events", column_alias="ts", source_granularity=source_grain, time_range_constraint=constraint
    )
    rendered = sql_client.sql_plan_renderer.expr_renderer.render_sql_expr(predicate)
    result = sql_client.query(
        f"""
        SELECT id FROM (VALUES
            (1, TIMESTAMP '2024-02-29 10:00:00.499'),
            (2, TIMESTAMP '2024-02-29 10:00:00.500'),
            (3, TIMESTAMP '2024-02-29 23:59:59.999'),
            (4, TIMESTAMP '2024-03-01 00:00:00')
        ) AS events(id, ts)
        WHERE {rendered.sql}
        ORDER BY id
        """
    )
    assert tuple(result.rows) == ((2,), (3,))


@pytest.mark.sql_engine_snapshot
def test_metric_time_dimension_transform_node_using_primary_time(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests converting a PlotTimeDimensionTransform node using the primary time dimension to SQL."""
    source_node = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST].read_node_mapping[
        "bookings_source"
    ]
    metric_time_dimension_transform_node = MetricTimeDimensionTransformNode.create(
        parent_node=source_node, aggregation_time_dimension_reference=TimeDimensionReference(element_name="ds")
    )
    convert_and_check(
        request=request,
        mf_test_configuration=mf_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        node=metric_time_dimension_transform_node,
    )


@pytest.mark.sql_engine_snapshot
def test_metric_time_dimension_transform_node_using_non_primary_time(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests converting a PlotTimeDimensionTransform node using a non-primary time dimension to SQL."""
    source_node = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST].read_node_mapping[
        "bookings_source"
    ]
    metric_time_dimension_transform_node = MetricTimeDimensionTransformNode.create(
        parent_node=source_node,
        aggregation_time_dimension_reference=TimeDimensionReference(element_name="paid_at"),
    )
    convert_and_check(
        request=request,
        mf_test_configuration=mf_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        node=metric_time_dimension_transform_node,
    )


@pytest.mark.sql_engine_snapshot
def test_simple_query_with_metric_time_dimension(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
    sql_client: SqlClient,
    dataflow_plan_builder: DataflowPlanBuilder,
) -> None:
    """Tests building a query that uses simple-metric inputs defined from 2 different time dimensions."""
    dataflow_plan = dataflow_plan_builder.build_plan(
        MetricFlowQuerySpec(
            metric_specs=(
                MetricSpec.create(element_name="bookings"),
                MetricSpec.create(element_name="booking_payments"),
            ),
            dimension_specs=(),
            time_dimension_specs=(MTD_SPEC_DAY,),
        )
    )

    convert_and_check(
        request=request,
        mf_test_configuration=mf_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        node=dataflow_plan.sink_node,
    )
