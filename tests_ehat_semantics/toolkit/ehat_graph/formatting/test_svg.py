from __future__ import annotations

import logging

import pytest
from _pytest.fixtures import FixtureRequest
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.test_helpers.svg_snapshot import write_svg_snapshot_for_review
from ehat_semantics.toolkit.ehat_graph.formatting.svg_formatter import SvgFormatter

from tests_ehat_semantics.toolkit.ehat_graph.flow_graph import FlowGraph

logger = logging.getLogger(__name__)


@pytest.mark.skip("SVG files are currently used for PR reviews.")
def test_format_to_svg(
    request: FixtureRequest, ehat_test_configuration: EhatTestConfiguration, flow_graph: FlowGraph
) -> None:
    """Check formatting of the graph to an SVG representation."""
    write_svg_snapshot_for_review(
        request=request,
        snapshot_configuration=ehat_test_configuration,
        svg_file_contents=flow_graph.format(SvgFormatter()),
    )
