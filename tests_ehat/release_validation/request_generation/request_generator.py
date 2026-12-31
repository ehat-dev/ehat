from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Sequence

from ehat.engine.ehat_engine import EhatQueryRequest
from ehat_semantic_interfaces.protocols import SemanticManifest


class EhatRequestGenerator(ABC):
    """ABC for a class to generate requests for testing."""

    @abstractmethod
    def generate_requests(self, semantic_manifest: SemanticManifest) -> Sequence[EhatQueryRequest]:  # noqa: D102
        raise NotImplementedError
