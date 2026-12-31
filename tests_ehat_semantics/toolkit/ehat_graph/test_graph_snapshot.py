from __future__ import annotations

import logging

from _pytest.fixtures import FixtureRequest
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration

from tests_ehat_semantics.helpers.graph_helpers import assert_graph_snapshot_equal
from tests_ehat_semantics.toolkit.ehat_graph.flow_graph import FlowGraph

logger = logging.getLogger(__name__)


def test_graph_snapshot(
    request: FixtureRequest, ehat_test_configuration: EhatTestConfiguration, flow_graph: FlowGraph
) -> None:
    """Check the graph snapshot."""
    assert_graph_snapshot_equal(request=request, snapshot_configuration=ehat_test_configuration, graph=flow_graph)
