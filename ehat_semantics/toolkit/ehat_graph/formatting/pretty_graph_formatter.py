from __future__ import annotations

import logging
import typing

from ehat_semantics.toolkit.ehat_graph.formatting.graph_formatter import EhatGraphFormatter
from ehat_semantics.toolkit.ehat_logging.pretty_print import ehat_pformat
from typing_extensions import override

if typing.TYPE_CHECKING:
    from ehat_semantics.toolkit.ehat_graph.ehat_graph import EhatGraph

logger = logging.getLogger(__name__)


class PrettyFormatGraphFormatter(EhatGraphFormatter):
    """Formats a graph using `ehat_pformat()`."""

    @override
    def format_graph(self, graph: EhatGraph) -> str:
        return ehat_pformat(graph)
