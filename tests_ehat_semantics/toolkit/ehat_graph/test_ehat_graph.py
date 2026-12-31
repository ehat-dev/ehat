from __future__ import annotations

import logging

from _pytest.fixtures import FixtureRequest
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.test_helpers.snapshot_helpers import assert_str_snapshot_equal
from ehat_semantics.toolkit.ehat_graph.formatting.pretty_graph_formatter import PrettyFormatGraphFormatter

from tests_ehat_semantics.toolkit.ehat_graph.flow_graph import FlowGraph

logger = logging.getLogger(__name__)


def test_pretty_format(
    request: FixtureRequest, ehat_test_configuration: EhatTestConfiguration, flow_graph: FlowGraph
) -> None:
    """Check formatting of the graph using `PrettyFormatGraphFormatter`."""
    assert_str_snapshot_equal(
        request=request,
        snapshot_configuration=ehat_test_configuration,
        snapshot_str=flow_graph.format(PrettyFormatGraphFormatter()),
    )
