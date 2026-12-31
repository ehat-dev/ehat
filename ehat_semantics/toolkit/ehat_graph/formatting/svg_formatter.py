from __future__ import annotations

import logging
import typing
from typing import Optional

from ehat_semantics.errors.error_classes import GraphvizException
from ehat_semantics.toolkit.ehat_graph.formatting.ehat_to_graphical_dot import (
    EhatGraphToGraphicalDotConverter,
)
from ehat_semantics.toolkit.ehat_graph.formatting.graph_formatter import EhatGraphFormatter
from ehat_semantics.toolkit.ehat_logging.lazy_formattable import LazyFormat
from typing_extensions import override

if typing.TYPE_CHECKING:
    from ehat_semantics.toolkit.ehat_graph.ehat_graph import (
        EhatGraph,
    )

logger = logging.getLogger(__name__)


class SvgFormatter(EhatGraphFormatter):
    """Format a graph as an SVG that can be displayed in a browser."""

    def __init__(self, converter: Optional[EhatGraphToGraphicalDotConverter] = None) -> None:  # noqa: D107
        self._ehat_to_dot_graph_converter = converter or EhatGraphToGraphicalDotConverter()
        self._verbose_debug_logs = False

    @override
    def format_graph(self, graph: EhatGraph) -> str:
        """Format the graph to the SVG image format using `graphviz`."""
        result = self._ehat_to_dot_graph_converter.convert_graph(graph)
        if self._verbose_debug_logs:
            logger.debug(
                LazyFormat(
                    "Converted graph to graphical DOT",
                    dot_source=result.dot_graph.source,
                    dot_elements=result.dot_element_set,
                )
            )

        try:
            return result.dot_graph.pipe(format="svg").decode("utf-8")
        except Exception as e:
            raise GraphvizException(
                LazyFormat(
                    "Error generating SVG",
                    result=result,
                )
            ) from e
