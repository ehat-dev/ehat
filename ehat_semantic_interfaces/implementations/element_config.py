from __future__ import annotations

from typing import Any, Dict

from typing_extensions import override

from ehat_pydantic_shim import Field, validator
from ehat_semantic_interfaces.implementations.base import HashableBaseModel
from ehat_semantic_interfaces.parsing.yaml_loader import PARSING_CONTEXT_KEY
from ehat_semantic_interfaces.protocols.meta import SemanticLayerElementConfig
from ehat_semantic_interfaces.protocols.protocol_hint import ProtocolHint


def _without_parsing_context(value: Any) -> Any:  # type: ignore[misc]
    """Remove what the YAML loader adds to each mapping, e.g. `{"owner": "me", "__parsing_context__": ...}`."""
    if isinstance(value, dict):
        return {key: _without_parsing_context(item) for key, item in value.items() if key != PARSING_CONTEXT_KEY}
    if isinstance(value, list):
        return [_without_parsing_context(item) for item in value]
    return value


class PydanticSemanticLayerElementConfig(HashableBaseModel, ProtocolHint[SemanticLayerElementConfig]):
    """PydanticDimension config."""

    @override
    def _implements_protocol(self) -> SemanticLayerElementConfig:  # noqa: D102
        return self

    meta: Dict[str, Any] = Field(default_factory=dict)  # type: ignore[misc]

    @validator("meta", pre=True)
    @classmethod
    def _remove_parsing_context(cls, value: Any) -> Any:  # type: ignore[misc]
        """`meta` can have any keys, so the parsing context would otherwise stay in there and can't be converted to JSON."""
        return _without_parsing_context(value)
