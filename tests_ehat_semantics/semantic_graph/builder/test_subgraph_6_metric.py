from __future__ import annotations

import logging

from _pytest.fixtures import FixtureRequest
from ehat_semantics.semantic_graph.builder.metric_subgraph import ComplexMetricSubgraphGenerator
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.toolkit.string_helpers import ehat_dedent

from ehat_semantic_interfaces.protocols import SemanticManifest
from tests_ehat_semantics.semantic_graph.builder.subgraph_test_helpers import (
    check_graph_build,
)

logger = logging.getLogger(__name__)


def test_derived_metric_manifest(  # noqa: D103
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    sg_05_derived_metric_manifest: SemanticManifest,
) -> None:
    """Test generation of the metric subgraph using the derived-metric manifest."""
    check_graph_build(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        semantic_manifest=sg_05_derived_metric_manifest,
        subgraph_generators=[ComplexMetricSubgraphGenerator],
        expectation_description=ehat_dedent(
            """
            The graph should show a complex-metric node that has edges to simple-metric nodes.
            """
        ),
    )
