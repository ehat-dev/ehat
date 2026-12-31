from __future__ import annotations

import logging

from ehat_semantics.errors.error_classes import EhatInternalError

logger = logging.getLogger(__name__)


class SemanticGraphTraversalError(EhatInternalError):
    """Raised when an unexpected condition is encountered during semantic-graph traversal."""

    pass
