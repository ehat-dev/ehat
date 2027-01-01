from __future__ import annotations

from typing import Any, Dict

from typing_extensions import override

from ehat_pydantic_shim import Field
from ehat_semantic_interfaces.implementations.base import HashableBaseModel
from ehat_semantic_interfaces.protocols.meta import SemanticLayerElementConfig
from ehat_semantic_interfaces.protocols.protocol_hint import ProtocolHint


class PydanticSemanticLayerElementConfig(HashableBaseModel, ProtocolHint[SemanticLayerElementConfig]):
    """PydanticDimension config."""

    @override
    def _implements_protocol(self) -> SemanticLayerElementConfig:  # noqa: D102
        return self

    meta: Dict[str, Any] = Field(default_factory=dict)  # type: ignore[misc]
