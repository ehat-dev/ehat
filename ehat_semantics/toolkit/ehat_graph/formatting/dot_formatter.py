from __future__ import annotations

from ehat_semantics.toolkit.ehat_graph.ehat_graph import EhatGraph
from ehat_semantics.toolkit.ehat_graph.formatting.ehat_to_dot import (
    EhatGraphToDotConverter,
)
from ehat_semantics.toolkit.ehat_graph.formatting.graph_formatter import (
    EhatGraphFormatter,
)
from typing_extensions import override


class DotNotationFormatter(EhatGraphFormatter):
    """Formats a graph to DOT notation (see https://graphviz.org/doc/info/lang.html)."""

    def __init__(self) -> None:  # noqa: D107
        super().__init__()
        self._ehat_to_dot_graph_converter = EhatGraphToDotConverter()

    @override
    def format_graph(self, graph: EhatGraph) -> str:
        result = self._ehat_to_dot_graph_converter.convert_graph(graph)
        return result.dot_graph.source
