from __future__ import annotations

import logging
from typing import FrozenSet, Mapping

from _pytest.fixtures import FixtureRequest
from ehat_semantics.specs.simple_metric_input_spec import SimpleMetricInputSpec
from ehat_semantics.specs.spec_set import InstanceSpecSet
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.test_helpers.snapshot_helpers import (
    assert_str_snapshot_equal,
    make_schema_replacement_function,
)
from ehat_semantics.toolkit.string_helpers import ehat_indent

from ehat.dataflow.dataflow_plan import (
    DataflowPlanNode,
)
from ehat.dataflow.dataflow_plan_analyzer import DataflowPlanAnalyzer
from ehat.dataflow.nodes.filter_elements import SelectorNode
from ehat.plan_conversion.to_sql_plan.dataflow_to_sql import DataflowToSqlPlanConverter
from ehat.protocols.sql_client import SqlEngine
from ehat.sql.optimizer.optimization_levels import SqlGenerationOptionSet, SqlOptimizationLevel
from ehat.sql.render.sql_plan_renderer import DefaultSqlPlanRenderer
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture, SemanticManifestSetup

logger = logging.getLogger(__name__)


def convert_and_check(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    node: DataflowPlanNode,
    nodes_to_convert_to_cte: FrozenSet[DataflowPlanNode],
) -> None:
    """Convert the dataflow plan to SQL and compare with snapshots."""
    # Generate without CTEs
    optimizers = SqlGenerationOptionSet.options_for_level(SqlOptimizationLevel.O5, SqlEngine.DUCKDB.features).optimizers
    conversion_result = dataflow_to_sql_converter.convert_using_specifics(
        dataflow_plan_node=node,
        sql_query_plan_id=None,
        optimizers=optimizers,
        nodes_to_convert_to_cte=frozenset(),
        output_column_orderer=None,
    )
    sql_plan_without_cte = conversion_result.sql_plan

    # Generate with CTEs
    conversion_result = dataflow_to_sql_converter.convert_using_specifics(
        dataflow_plan_node=node,
        sql_query_plan_id=None,
        optimizers=optimizers,
        nodes_to_convert_to_cte=nodes_to_convert_to_cte,
        output_column_orderer=None,
    )
    sql_plan_with_cte = conversion_result.sql_plan
    renderer = DefaultSqlPlanRenderer()

    lines = [
        "sql_without_cte:",
        ehat_indent(renderer.render_sql_plan(sql_plan_without_cte).sql),
        "\n",
        "sql_with_cte:",
        ehat_indent(renderer.render_sql_plan(sql_plan_with_cte).sql),
    ]

    assert_str_snapshot_equal(
        request=request,
        snapshot_configuration=ehat_test_configuration,
        snapshot_id="result",
        snapshot_str="\n".join(lines),
        incomparable_strings_replacement_function=make_schema_replacement_function(
            system_schema=ehat_test_configuration.ehat_system_schema,
            source_schema=ehat_test_configuration.ehat_source_schema,
        ),
    )


def test_cte_for_simple_dataflow_plan(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """Test a simple case for generating a CTE for a specific dataflow plan node."""
    simple_metric_input_spec = SimpleMetricInputSpec(
        element_name="bookings",
    )
    source_node = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST].read_node_mapping[
        "bookings_source"
    ]
    selector_node = SelectorNode.create(
        parent_node=source_node, include_specs=InstanceSpecSet(simple_metric_input_specs=(simple_metric_input_spec,))
    )

    convert_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=dataflow_to_sql_converter,
        node=selector_node,
        nodes_to_convert_to_cte=frozenset(
            [
                source_node,
            ]
        ),
    )


def test_nested_cte(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """Check generation of nested CTEs.

    `metric_level_1_index_0` and `metric_level_1_index_1` share input metrics `metric_level_0_index_0` and
    `metric_level_0_index_1`. This checks that CTEs are generated for `metric_level_0_index_0` and
    `metric_level_0_index_1`. In addition, a CTE can be generated for `bookings` since it's an input metric to both.
    """
    engine_test_fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.DERIVED_METRICS_MANIFEST]

    parse_result = engine_test_fixture.query_parser.parse_and_validate_query(
        metric_names=["metric_level_1_index_0", "metric_level_1_index_1"],
        group_by_names=["metric_time"],
    )
    dataflow_plan = engine_test_fixture.dataflow_plan_builder.build_plan(
        parse_result.query_spec, optimizations=frozenset()
    )
    common_nodes = DataflowPlanAnalyzer.find_common_branches(dataflow_plan)

    convert_and_check(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dataflow_to_sql_converter=engine_test_fixture.dataflow_to_sql_converter,
        node=dataflow_plan.sink_node,
        nodes_to_convert_to_cte=frozenset(common_nodes),
    )
