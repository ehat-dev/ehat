from __future__ import annotations

from typing import Sequence

from typing_extensions import override

from ehat.engine.ehat_engine import EhatQueryRequest
from ehat_semantic_interfaces.protocols import SemanticManifest
from tests_ehat.release_validation.request_generation.request_generator import EhatRequestGenerator


class SavedQueryRequestGenerator(EhatRequestGenerator):
    """Generate a request for each saved query in the manifest."""

    @override
    def generate_requests(self, semantic_manifest: SemanticManifest) -> Sequence[EhatQueryRequest]:
        return tuple(
            EhatQueryRequest.create(saved_query_name=saved_query.name)
            for saved_query in semantic_manifest.saved_queries
        )
