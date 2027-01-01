"""Tests cumulative metric query rendering by comparing rendered output against snapshot files."""

from __future__ import annotations

import re
from typing import Mapping

import pytest
from _pytest.fixtures import FixtureRequest
from ehat_semantics.filters.time_constraint import TimeRangeConstraint
from ehat_semantics.query.query_parser import EhatQueryParser
from ehat_semantics.specs.column_assoc import ColumnAssociationResolver
from ehat_semantics.specs.metric_spec import MetricSpec
from ehat_semantics.specs.query_spec import EhatQuerySpec
from ehat_semantics.specs.time_dimension_spec import TimeDimensionSpec
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.test_helpers.metric_time_dimension import (
    MTD_SPEC_DAY,
    MTD_SPEC_MONTH,
    MTD_SPEC_QUARTER,
    MTD_SPEC_WEEK,
    MTD_SPEC_YEAR,
)
from ehat_semantics.time.granularity import ExpandedTimeGranularity

from ehat.dataflow.builder.dataflow_plan_builder import DataflowPlanBuilder
from ehat.plan_conversion.to_sql_plan.dataflow_to_sql import DataflowToSqlPlanConverter
from ehat.protocols.sql_client import SqlClient, SqlEngine
from ehat.sql.render.sql_plan_renderer import DefaultSqlPlanRenderer
from ehat_semantic_interfaces.implementations.filters.where_filter import PydanticWhereFilter
from ehat_semantic_interfaces.naming.keywords import METRIC_TIME_ELEMENT_NAME
from ehat_semantic_interfaces.references import EntityReference
from ehat_semantic_interfaces.test_utils import as_datetime
from ehat_semantic_interfaces.type_enums.time_granularity import TimeGranularity
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture, SemanticManifestSetup
from tests_ehat.query_rendering.compare_rendered_query import render_and_check


@pytest.mark.sql_engine_snapshot
def test_cumulative_metric(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests rendering a basic cumulative metric query."""
    query_spec = EhatQuerySpec(
        metric_specs=(MetricSpec.create(element_name="trailing_2_months_revenue"),),
        time_dimension_specs=(
            TimeDimensionSpec(
                element_name="ds",
                entity_links=(),
                time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.DAY),
            ),
        ),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=query_spec,
    )


@pytest.mark.sql_engine_snapshot
def test_cumulative_metric_with_time_constraint(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests rendering a cumulative metric query with an adjustable time constraint.

    Not all query inputs with time constraint filters allow us to adjust the time constraint to include the full
    span of input data for a cumulative metric, but when we receive a time constraint filter expression we can
    automatically adjust it should render a query similar to this one.
    """
    query_spec = EhatQuerySpec(
        metric_specs=(MetricSpec.create(element_name="trailing_2_months_revenue"),),
        dimension_specs=(),
        time_dimension_specs=(
            TimeDimensionSpec(
                element_name="metric_time",
                entity_links=(),
                time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.DAY),
            ),
        ),
        time_range_constraint=TimeRangeConstraint(
            start_time=as_datetime("2020-01-01"), end_time=as_datetime("2020-01-01")
        ),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=query_spec,
    )


@pytest.mark.sql_engine_snapshot
def test_cumulative_metric_with_non_adjustable_time_filter(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    column_association_resolver: ColumnAssociationResolver,
    query_parser: EhatQueryParser,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests rendering a cumulative metric query with a time filter that cannot be automatically adjusted.

    Not all query inputs with time constraint filters allow us to adjust the time constraint to include the full
    span of input data for a cumulative metric. When we do not have an adjustable time filter we must include all
    input data in order to ensure the cumulative metric is correct.
    """
    query_spec = query_parser.parse_and_validate_query(
        metric_names=("every_two_days_bookers",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
        where_constraints=[
            PydanticWhereFilter(
                where_sql_template=(
                    "{{ TimeDimension('metric_time', 'day') }} = '2020-01-03' "
                    "or {{ TimeDimension('metric_time', 'day') }} = '2020-01-07'"
                )
            )
        ],
    ).query_spec

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=query_spec,
    )


@pytest.mark.sql_engine_snapshot
def test_cumulative_metric_no_ds(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests rendering a cumulative metric with no time dimension specified."""
    query_spec = EhatQuerySpec(
        metric_specs=(MetricSpec.create(element_name="trailing_2_months_revenue"),),
        time_dimension_specs=(),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=query_spec,
    )


@pytest.mark.sql_engine_snapshot
def test_cumulative_metric_no_window(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests rendering a query where there is a windowless cumulative metric to compute."""
    query_spec = EhatQuerySpec(
        metric_specs=(MetricSpec.create(element_name="revenue_all_time"),),
        time_dimension_specs=(
            TimeDimensionSpec(
                element_name="ds",
                entity_links=(),
                time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.MONTH),
            ),
        ),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=query_spec,
    )


@pytest.mark.sql_engine_snapshot
def test_cumulative_metric_no_window_with_time_constraint(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests rendering a query for a windowless cumulative metric query with an adjustable time constraint."""
    query_spec = EhatQuerySpec(
        metric_specs=(MetricSpec.create(element_name="revenue_all_time"),),
        time_dimension_specs=(MTD_SPEC_DAY,),
        time_range_constraint=TimeRangeConstraint(
            start_time=as_datetime("2020-01-01"), end_time=as_datetime("2020-01-01")
        ),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=query_spec,
    )


@pytest.mark.parametrize("sql_engine", tuple(SqlEngine))
def test_month_to_date_condition(
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    sql_engine: SqlEngine,
) -> None:
    """In ClickHouse, Redshift and Snowflake, equal months can have different starts, as the time zones can differ."""
    query_spec = EhatQuerySpec(
        metric_specs=(MetricSpec.create(element_name="revenue_mtd"),), time_dimension_specs=(MTD_SPEC_DAY,)
    )
    sql_plan = dataflow_to_sql_converter.convert_to_sql_plan(
        sql_engine_type=sql_engine,
        dataflow_plan_node=dataflow_plan_builder.build_plan(query_spec).sink_node,
    ).sql_plan
    sql = DefaultSqlPlanRenderer().render_sql_plan(sql_plan).sql
    has_time_zones = sql_engine in (SqlEngine.CLICKHOUSE, SqlEngine.REDSHIFT, SqlEngine.SNOWFLAKE)
    compares_months = len(re.findall(r"DATE_TRUNC\('month', \S+\) = DATE_TRUNC\('month', ", sql)) == 1
    compares_range = len(re.findall(r">= DATE_TRUNC\('month', ", sql)) == 1
    if (compares_months, compares_range) != (not has_time_zones, has_time_zones):
        pytest.fail(f"Unexpected condition for {sql_engine} in:\n{sql}")


@pytest.mark.sql_engine_snapshot
def test_cumulative_metric_grain_to_date(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests rendering a query against a grain_to_date cumulative metric."""
    query_spec = EhatQuerySpec(
        metric_specs=(MetricSpec.create(element_name="revenue_mtd"),),
        time_dimension_specs=(
            TimeDimensionSpec(
                element_name="ds",
                entity_links=(),
                time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.MONTH),
            ),
        ),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=query_spec,
    )


@pytest.mark.skip("Test is currently broken")
@pytest.mark.sql_engine_snapshot
def test_cumulative_metric_month(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    extended_date_dataflow_plan_builder: DataflowPlanBuilder,
    extended_date_dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests rendering a query for a cumulative metric based on a monthly time dimension."""
    query_spec = EhatQuerySpec(
        metric_specs=(MetricSpec.create(element_name="trailing_3_months_bookings"),),
        time_dimension_specs=(MTD_SPEC_MONTH,),
        time_range_constraint=TimeRangeConstraint(
            start_time=as_datetime("2020-03-05"), end_time=as_datetime("2021-01-04")
        ),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=extended_date_dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=extended_date_dataflow_plan_builder,
        query_spec=query_spec,
    )


@pytest.mark.sql_engine_snapshot
def test_cumulative_metric_with_agg_time_dimension(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests rendering a query for a cumulative metric queried with agg time dimension."""
    query_spec = EhatQuerySpec(
        metric_specs=(MetricSpec.create(element_name="trailing_2_months_revenue"),),
        time_dimension_specs=(
            TimeDimensionSpec(
                element_name="ds",
                entity_links=(EntityReference("revenue_instance"),),
                time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.DAY),
            ),
        ),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=query_spec,
    )


@pytest.mark.sql_engine_snapshot
def test_cumulative_metric_with_multiple_agg_time_dimensions(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests rendering a query for a cumulative metric queried with multiple agg time dimensions."""
    query_spec = EhatQuerySpec(
        metric_specs=(MetricSpec.create(element_name="trailing_2_months_revenue"),),
        time_dimension_specs=(
            TimeDimensionSpec(
                element_name="ds",
                entity_links=(EntityReference("revenue_instance"),),
                time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.DAY),
            ),
            TimeDimensionSpec(
                element_name="ds",
                entity_links=(EntityReference("revenue_instance"),),
                time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.MONTH),
            ),
        ),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=query_spec,
    )


@pytest.mark.sql_engine_snapshot
def test_cumulative_metric_with_multiple_metric_time_dimensions(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests rendering a query for a cumulative metric queried with multiple metric time dimensions."""
    query_spec = EhatQuerySpec(
        metric_specs=(MetricSpec.create(element_name="trailing_2_months_revenue"),),
        time_dimension_specs=(MTD_SPEC_DAY, MTD_SPEC_MONTH),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=query_spec,
    )


@pytest.mark.sql_engine_snapshot
def test_cumulative_metric_with_agg_time_and_metric_time(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests rendering a query for a cumulative metric queried with one agg time dimension and one metric time dimension."""
    query_spec = EhatQuerySpec(
        metric_specs=(MetricSpec.create(element_name="trailing_2_months_revenue"),),
        time_dimension_specs=(
            MTD_SPEC_DAY,
            TimeDimensionSpec(
                element_name="ds",
                entity_links=(EntityReference("revenue_instance"),),
                time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.MONTH),
            ),
        ),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=query_spec,
    )


@pytest.mark.sql_engine_snapshot
def test_cumulative_metric_with_non_default_grain(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests rendering a query for a cumulative all-time metric queried with non-default grain."""
    query_spec = EhatQuerySpec(
        metric_specs=(MetricSpec.create(element_name="revenue_all_time"),),
        time_dimension_specs=(MTD_SPEC_WEEK,),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=query_spec,
    )


@pytest.mark.sql_engine_snapshot
def test_window_metric_with_non_default_grain(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests rendering a query for a cumulative window metric queried with non-default grain."""
    query_spec = EhatQuerySpec(
        metric_specs=(MetricSpec.create(element_name="trailing_2_months_revenue"),),
        time_dimension_specs=(MTD_SPEC_YEAR,),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=query_spec,
    )


@pytest.mark.sql_engine_snapshot
def test_grain_to_date_metric_with_non_default_grain(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests rendering a query for a cumulative grain to date metric queried with non-default grain."""
    query_spec = EhatQuerySpec(
        metric_specs=(MetricSpec.create(element_name="revenue_mtd"),),
        time_dimension_specs=(MTD_SPEC_MONTH,),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=query_spec,
    )


@pytest.mark.sql_engine_snapshot
def test_window_metric_with_non_default_grains(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests rendering a query for a cumulative window metric queried with non-default grains.

    Uses both metric_time and agg_time_dimension. Excludes default grain.
    """
    query_spec = EhatQuerySpec(
        metric_specs=(MetricSpec.create(element_name="every_two_days_bookers_fill_nulls_with_0"),),
        time_dimension_specs=(
            MTD_SPEC_WEEK,
            TimeDimensionSpec(
                element_name="ds",
                entity_links=(EntityReference("booking"),),
                time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.MONTH),
            ),
        ),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=query_spec,
    )


@pytest.mark.sql_engine_snapshot
def test_grain_to_date_metric_with_non_default_grains(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests rendering a query for a cumulative grain to date metric queried with non-default grains.

    Uses agg time dimension instead of metric_time. Excludes default grain.
    """
    query_spec = EhatQuerySpec(
        metric_specs=(MetricSpec.create(element_name="revenue_mtd"),),
        time_dimension_specs=(
            TimeDimensionSpec(
                element_name="ds",
                entity_links=(EntityReference("revenue_instance"),),
                time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.QUARTER),
            ),
            TimeDimensionSpec(
                element_name="ds",
                entity_links=(EntityReference("revenue_instance"),),
                time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.YEAR),
            ),
        ),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=query_spec,
    )


@pytest.mark.sql_engine_snapshot
def test_all_time_metric_with_non_default_grains(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Tests rendering a query for a cumulative all-time metric queried with non-default grains.

    Uses only metric_time. Excludes default grain.
    """
    query_spec = EhatQuerySpec(
        metric_specs=(MetricSpec.create(element_name="revenue_all_time"),),
        time_dimension_specs=(MTD_SPEC_WEEK, MTD_SPEC_QUARTER),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=query_spec,
    )


@pytest.mark.sql_engine_snapshot
def test_derived_cumulative_metric_with_non_default_grains(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Test querying a derived metric with a cumulative input metric using non-default grains."""
    query_spec = EhatQuerySpec(
        metric_specs=(MetricSpec.create(element_name="trailing_2_months_revenue_sub_10"),),
        time_dimension_specs=(MTD_SPEC_WEEK,),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=query_spec,
    )


@pytest.mark.sql_engine_snapshot
def test_cumulative_metric_with_metric_definition_filter(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
    sql_client: SqlClient,
    query_parser: EhatQueryParser,
) -> None:
    """Tests rendering a cumulative metric that has a filter defined in the YAML metric definition."""
    parsed_query = query_parser.parse_and_validate_query(
        metric_names=("trailing_2_months_revenue_with_filter",),
        group_by_names=("metric_time__day",),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=parsed_query.query_spec,
    )


@pytest.mark.sql_engine_snapshot
def test_cumulative_distinct_count_by_month_and_group(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    sql_client: SqlClient,
    query_parser: EhatQueryParser,
) -> None:
    """Tests that rows are only joined to the days that can have the first value of a month.

    BigQuery groups by the names of selected columns, so each grouped column has to be selected with a name of its own.
    """
    parsed_query = query_parser.parse_and_validate_query(
        metric_names=("every_two_days_bookers",),
        group_by_names=("metric_time__month", "booking__is_instant"),
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=parsed_query.query_spec,
    )


# TODO: write the following tests when unblocked
# - Query cumulative metric with non-day default_grain (using default grain and non-default grain)
# - Query 2 metrics with different default_grains using metric_time (no grain specified)
# - If default grain is WEEK, query with a higher grain (check that we still get correct values)
# - Query cumulative metric with sub-daily grain


@pytest.mark.sql_engine_snapshot
def test_all_time_metric_by_entity(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    sql_client: SqlClient,
    query_parser: EhatQueryParser,
) -> None:
    """Tests that each day is joined to the running total of each user, instead of to all earlier days."""
    parsed_query = query_parser.parse_and_validate_query(
        metric_names=("revenue_all_time",), group_by_names=("metric_time__day", "user")
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=parsed_query.query_spec,
    )


@pytest.mark.sql_engine_snapshot
def test_all_time_metric_by_dimension(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    sql_client: SqlClient,
    query_parser: EhatQueryParser,
) -> None:
    """Tests the same for a dimension. BigQuery can't partition by a FLOAT64, so it still joins all earlier days."""
    parsed_query = query_parser.parse_and_validate_query(
        metric_names=("revenue_all_time",), group_by_names=("metric_time__day", "user__home_state_latest")
    )

    render_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        dataflow_plan_builder=dataflow_plan_builder,
        query_spec=parsed_query.query_spec,
    )
