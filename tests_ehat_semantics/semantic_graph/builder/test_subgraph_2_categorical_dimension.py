from __future__ import annotations

import logging

from _pytest.fixtures import FixtureRequest
from ehat_semantics.semantic_graph.builder.categorical_dimension_subgraph import (
    CategoricalDimensionSubgraphGenerator,
)
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.toolkit.string_helpers import ehat_dedent

from ehat_semantic_interfaces.protocols import SemanticManifest
from tests_ehat_semantics.semantic_graph.builder.subgraph_test_helpers import (
    check_graph_build,
)

logger = logging.getLogger(__name__)


def test_single_join_manifest(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    sg_02_single_join_manifest: SemanticManifest,
) -> None:
    """Test generation of the categorical-dimension subgraph using the single-join manifest."""
    check_graph_build(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        semantic_manifest=sg_02_single_join_manifest,
        subgraph_generators=[
            CategoricalDimensionSubgraphGenerator,
        ],
        expectation_description=ehat_dedent(
            """
            The graph should show an edge to the categorical dimension.
            """
        ),
    )
