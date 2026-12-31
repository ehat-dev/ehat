from __future__ import annotations

import logging
import typing
from abc import ABC, abstractmethod

if typing.TYPE_CHECKING:
    from ehat_semantics.toolkit.ehat_graph.ehat_graph import EhatGraph

logger = logging.getLogger(__name__)


class EhatGraphFormatter(ABC):
    """Interface for a graph-to-text formatter."""

    @abstractmethod
    def format_graph(self, graph: EhatGraph) -> str:
        """Format the given graph to text."""
        raise NotImplementedError
