from __future__ import annotations

import logging
from typing import Mapping

import pytest
from _pytest.fixtures import FixtureRequest
from ehat_semantics.specs.dimension_spec import DimensionSpec
from ehat_semantics.specs.metric_spec import MetricSpec
from ehat_semantics.specs.query_spec import EhatQuerySpec
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.test_helpers.snapshot_helpers import assert_plan_snapshot_text_equal

from ehat.dataflow.builder.dataflow_plan_builder import DataflowPlanBuilder
from ehat_semantic_interfaces.references import EntityReference
from tests_ehat.dataflow_plan_to_svg import display_graph_if_requested
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture, SemanticManifestSetup
from tests_ehat.fixtures.sql_client_fixtures import sql_client  # noqa: F401, F403

logger = logging.getLogger(__name__)


@pytest.fixture
def cyclic_join_manifest_dataflow_plan_builder(  # noqa: D103
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture]
) -> DataflowPlanBuilder:
    return ehat_engine_test_fixture_mapping[SemanticManifestSetup.CYCLIC_JOIN_MANIFEST].dataflow_plan_builder


def test_cyclic_join(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    cyclic_join_manifest_dataflow_plan_builder: DataflowPlanBuilder,
) -> None:
    """Tests that sources with the same joinable keys don't cause cycle issues."""
    dataflow_plan = cyclic_join_manifest_dataflow_plan_builder.build_plan(
        EhatQuerySpec(
            metric_specs=(MetricSpec.create(element_name="listings"),),
            dimension_specs=(
                DimensionSpec(
                    element_name="capacity_latest",
                    entity_links=(EntityReference(element_name="cyclic_entity"),),
                ),
            ),
        ),
        optimizations=frozenset(),
    )

    assert_plan_snapshot_text_equal(
        request=request,
        snapshot_configuration=ehat_test_configuration,
        plan=dataflow_plan,
        plan_snapshot_text=dataflow_plan.structure_text(),
    )

    display_graph_if_requested(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        dag_graph=dataflow_plan,
    )
