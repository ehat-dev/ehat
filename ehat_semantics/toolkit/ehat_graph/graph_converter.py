from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Generic, TypeVar

from ehat_semantics.toolkit.ehat_graph.ehat_graph import EhatGraph

logger = logging.getLogger(__name__)


OutputGraphT = TypeVar("OutputGraphT")


class EhatGraphConverter(Generic[OutputGraphT], ABC):
    """Base class for a class that converts graphs."""

    @abstractmethod
    def convert_graph(self, graph: EhatGraph) -> OutputGraphT:
        """Convert the graph to the given output type."""
        raise NotImplementedError()
