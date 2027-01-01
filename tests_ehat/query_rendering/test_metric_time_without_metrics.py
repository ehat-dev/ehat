from __future__ import annotations

import datetime

import pytest
from _pytest.fixtures import FixtureRequest
from ehat_semantics.filters.time_constraint import TimeRangeConstraint
from ehat_semantics.specs.dimension_spec import DimensionSpec
from ehat_semantics.specs.query_spec import EhatQuerySpec
from ehat_semantics.specs.time_dimension_spec import TimeDimensionSpec
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.test_helpers.metric_time_dimension import MTD_SPEC_DAY
from ehat_semantics.time.granularity import ExpandedTimeGranularity

from ehat.dataflow.builder.dataflow_plan_builder import DataflowPlanBuilder
from ehat.plan_conversion.to_sql_plan.dataflow_to_sql import DataflowToSqlPlanConverter
from ehat.protocols.sql_client import SqlClient
from ehat_semantic_interfaces.references import EntityReference
from ehat_semantic_interfaces.type_enums.time_granularity import TimeGranularity
from tests_ehat.plan_conversion.test_dataflow_to_sql_plan import convert_and_check


@pytest.mark.sql_engine_snapshot
def test_metric_time_only(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    sql_client: SqlClient,
) -> None:
    """Tests querying only metric time."""
    dataflow_plan = dataflow_plan_builder.build_plan_for_distinct_values(
        query_spec=EhatQuerySpec(
            time_dimension_specs=(
                TimeDimensionSpec(
                    element_name="metric_time",
                    entity_links=(),
                    time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.DAY),
                ),
            ),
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
def test_metric_time_quarter_alone(  # noqa: D103
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    sql_client: SqlClient,
) -> None:
    dataflow_plan = dataflow_plan_builder.build_plan_for_distinct_values(
        query_spec=EhatQuerySpec(
            time_dimension_specs=(
                TimeDimensionSpec(
                    element_name="metric_time",
                    entity_links=(),
                    time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.QUARTER),
                ),
            ),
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
def test_metric_time_with_other_dimensions(  # noqa: D103
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    sql_client: SqlClient,
) -> None:
    dataflow_plan = dataflow_plan_builder.build_plan_for_distinct_values(
        EhatQuerySpec(
            time_dimension_specs=(MTD_SPEC_DAY,),
            dimension_specs=(
                DimensionSpec(element_name="home_state_latest", entity_links=(EntityReference("user"),)),
                DimensionSpec(element_name="is_lux_latest", entity_links=(EntityReference("listing"),)),
            ),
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
def test_dimensions_with_time_constraint(  # noqa: D103
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    sql_client: SqlClient,
) -> None:
    dataflow_plan = dataflow_plan_builder.build_plan_for_distinct_values(
        EhatQuerySpec(
            time_dimension_specs=(MTD_SPEC_DAY,),
            dimension_specs=(
                DimensionSpec(element_name="home_state_latest", entity_links=(EntityReference("user"),)),
                DimensionSpec(element_name="is_lux_latest", entity_links=(EntityReference("listing"),)),
            ),
            time_range_constraint=TimeRangeConstraint(
                start_time=datetime.datetime(2020, 1, 1), end_time=datetime.datetime(2020, 1, 3)
            ),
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
