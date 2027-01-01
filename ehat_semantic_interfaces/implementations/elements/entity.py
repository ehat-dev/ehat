from __future__ import annotations

from typing import Optional, Sequence

from ehat_pydantic_shim import Field
from ehat_semantic_interfaces.implementations.base import (
    HashableBaseModel,
    ModelWithMetadataParsing,
)
from ehat_semantic_interfaces.implementations.element_config import (
    PydanticSemanticLayerElementConfig,
)
from ehat_semantic_interfaces.implementations.metadata import PydanticMetadata
from ehat_semantic_interfaces.references import EntityReference
from ehat_semantic_interfaces.type_enums import EntityType


class PydanticEntity(HashableBaseModel, ModelWithMetadataParsing):
    """Describes a entity."""

    name: str
    description: Optional[str]
    type: EntityType
    # Another name for a foreign entity in queries. e.g. `buyer` and `seller` for two entities with the name `user`.
    role: Optional[str]
    # What the other model calls the rows of this one. e.g. `tags` for the rows of `order_tags` that belong to an order.
    related_name: Optional[str] = None
    # The entities that short names get to through this one, e.g. `customer` for the order of an event.
    default_path_to: Sequence[str] = Field(default_factory=list)
    expr: Optional[str] = None
    metadata: Optional[PydanticMetadata] = None
    label: Optional[str] = None
    config: Optional[PydanticSemanticLayerElementConfig]

    @property
    def reference(self) -> EntityReference:  # noqa: D102
        return EntityReference(element_name=self.name if self.role is None else self.role)

    @property
    def is_linkable_entity_type(self) -> bool:  # noqa: D102
        return self.type in (EntityType.PRIMARY, EntityType.UNIQUE, EntityType.NATURAL)
