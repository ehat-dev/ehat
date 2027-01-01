from __future__ import annotations

import pytest
from _pytest.fixtures import FixtureRequest
from ehat_semantics.specs.dimension_spec import DimensionSpec
from ehat_semantics.specs.metric_spec import MetricSpec
from ehat_semantics.specs.query_spec import EhatQuerySpec
from ehat_semantics.specs.time_dimension_spec import TimeDimensionSpec
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.time.granularity import ExpandedTimeGranularity

from ehat.dataflow.builder.dataflow_plan_builder import DataflowPlanBuilder
from ehat.plan_conversion.to_sql_plan.dataflow_to_sql import DataflowToSqlPlanConverter
from ehat.protocols.sql_client import SqlClient
from ehat_semantic_interfaces.references import EntityReference
from ehat_semantic_interfaces.type_enums.time_granularity import TimeGranularity
from tests_ehat.plan_conversion.test_dataflow_to_sql_plan import convert_and_check


@pytest.mark.sql_engine_snapshot
def test_conversion_rate(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    sql_client: SqlClient,
) -> None:
    """Test conversion metric data flow plan rendering."""
    dimension_spec = DimensionSpec(
        element_name="referrer_id",
        entity_links=(EntityReference(element_name="visit"),),
    )
    metric_spec = MetricSpec.create(element_name="visit_buy_conversion_rate")

    dataflow_plan = dataflow_plan_builder.build_plan(
        query_spec=EhatQuerySpec(
            metric_specs=(metric_spec,),
            dimension_specs=(dimension_spec,),
        ),
        optimizations=frozenset(),
    )

    convert_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        node=dataflow_plan.sink_node,
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_rate_with_window(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    sql_client: SqlClient,
) -> None:
    """Test conversion metric with a window data flow plan rendering."""
    dimension_spec = DimensionSpec(
        element_name="referrer_id",
        entity_links=(EntityReference(element_name="visit"),),
    )
    metric_time_spec = TimeDimensionSpec(
        element_name="metric_time",
        entity_links=(),
        time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.DAY),
    )
    metric_spec = MetricSpec.create(element_name="visit_buy_conversion_rate_7days")

    dataflow_plan = dataflow_plan_builder.build_plan(
        query_spec=EhatQuerySpec(
            metric_specs=(metric_spec,),
            dimension_specs=(dimension_spec,),
            time_dimension_specs=(metric_time_spec,),
        ),
        optimizations=frozenset(),
    )

    convert_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        node=dataflow_plan.sink_node,
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_rate_with_no_group_by(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    sql_client: SqlClient,
) -> None:
    """Test conversion metric with no group by data flow plan rendering."""
    metric_spec = MetricSpec.create(element_name="visit_buy_conversion_rate_7days")

    dataflow_plan = dataflow_plan_builder.build_plan(
        query_spec=EhatQuerySpec(
            metric_specs=(metric_spec,),
        ),
        optimizations=frozenset(),
    )

    convert_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        node=dataflow_plan.sink_node,
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_count_with_no_group_by(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    sql_client: SqlClient,
) -> None:
    """Test conversion metric with no group by data flow plan rendering."""
    metric_spec = MetricSpec.create(element_name="visit_buy_conversions")

    dataflow_plan = dataflow_plan_builder.build_plan(
        query_spec=EhatQuerySpec(
            metric_specs=(metric_spec,),
        ),
        optimizations=frozenset(),
    )

    convert_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        node=dataflow_plan.sink_node,
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_rate_with_constant_properties(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    sql_client: SqlClient,
) -> None:
    """Test conversion metric with constant properties by data flow plan rendering."""
    metric_spec = MetricSpec.create(element_name="visit_buy_conversion_rate_by_session")
    dimension_spec = DimensionSpec(
        element_name="referrer_id",
        entity_links=(EntityReference(element_name="visit"),),
    )
    metric_time_spec = TimeDimensionSpec(
        element_name="metric_time",
        entity_links=(),
        time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.DAY),
    )
    dataflow_plan = dataflow_plan_builder.build_plan(
        query_spec=EhatQuerySpec(
            metric_specs=(metric_spec,),
            dimension_specs=(dimension_spec,),
            time_dimension_specs=(metric_time_spec,),
        ),
        optimizations=frozenset(),
    )

    convert_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        node=dataflow_plan.sink_node,
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_metric_join_to_timespine_and_fill_nulls_with_0(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    sql_client: SqlClient,
) -> None:
    """Test conversion metric that joins to time spine and fills nulls with 0."""
    metric_spec = MetricSpec.create(element_name="visit_buy_conversion_rate_7days_fill_nulls_with_0")
    metric_time_spec = TimeDimensionSpec(
        element_name="metric_time",
        entity_links=(),
        time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.DAY),
    )
    dataflow_plan = dataflow_plan_builder.build_plan(
        query_spec=EhatQuerySpec(
            metric_specs=(metric_spec,),
            time_dimension_specs=(metric_time_spec,),
        ),
        optimizations=frozenset(),
    )

    convert_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        sql_client=sql_client,
        node=dataflow_plan.sink_node,
    )
