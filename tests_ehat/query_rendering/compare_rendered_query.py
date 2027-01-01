"""Centralizes useful functions for comparing two different rendered queries."""

from __future__ import annotations

from typing import Optional

from _pytest.fixtures import FixtureRequest
from ehat_semantics.dag.ehat_dag import DagId
from ehat_semantics.specs.query_spec import EhatQuerySpec
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.toolkit.string_helpers import ehat_wrap

from ehat.dataflow.builder.dataflow_plan_builder import DataflowPlanBuilder
from ehat.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from ehat.plan_conversion.to_sql_plan.dataflow_to_sql import DataflowToSqlPlanConverter
from ehat.protocols.sql_client import SqlClient
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from tests_ehat.dataflow_plan_to_svg import display_graph_if_requested
from tests_ehat.sql.compare_sql_plan import assert_rendered_sql_from_plan_equal


def render_and_check(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    sql_client: SqlClient,
    query_spec: EhatQuerySpec,
    expectation_description: Optional[str] = None,
) -> None:
    """Renders an engine-specific query output from a given query, in both basic and optimized forms."""
    # Build and convert dataflow plan without optimizers

    # This wrapping behavior should be moved to the snapshot helpers in a separate PR as it will result in many
    # snapshot changes.
    expectation_description = ehat_wrap(expectation_description) if expectation_description is not None else None
    is_distinct_values_plan = not query_spec.metric_specs
    if is_distinct_values_plan:
        base_plan = dataflow_plan_builder.build_plan_for_distinct_values(
            query_spec=query_spec, optimizations=frozenset()
        )
    else:
        base_plan = dataflow_plan_builder.build_plan(query_spec, optimizations=frozenset())
    conversion_result = dataflow_to_sql_converter.convert_to_sql_plan(
        sql_engine_type=sql_client.sql_engine_type,
        dataflow_plan_node=base_plan.sink_node,
        optimization_level=SqlOptimizationLevel.O0,
        sql_query_plan_id=DagId.from_str("plan0"),
    )
    sql_query_plan = conversion_result.sql_plan
    display_graph_if_requested(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dag_graph=sql_query_plan,
    )

    assert_rendered_sql_from_plan_equal(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        sql_query_plan=sql_query_plan,
        sql_client=sql_client,
        expectation_description=expectation_description,
    )

    # Run dataflow -> sql conversion with all optimizers
    if is_distinct_values_plan:
        optimized_plan = dataflow_plan_builder.build_plan_for_distinct_values(
            query_spec, optimizations=DataflowPlanOptimization.all_optimizations()
        )
    else:
        optimized_plan = dataflow_plan_builder.build_plan(
            query_spec, optimizations=DataflowPlanOptimization.all_optimizations()
        )
    conversion_result = dataflow_to_sql_converter.convert_to_sql_plan(
        sql_engine_type=sql_client.sql_engine_type,
        dataflow_plan_node=optimized_plan.sink_node,
        sql_query_plan_id=DagId.from_str("plan0_optimized"),
    )
    sql_query_plan = conversion_result.sql_plan
    display_graph_if_requested(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dag_graph=sql_query_plan,
    )

    assert_rendered_sql_from_plan_equal(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        sql_query_plan=sql_query_plan,
        sql_client=sql_client,
        expectation_description=expectation_description,
    )
