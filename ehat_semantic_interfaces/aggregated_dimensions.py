"""Helpers for dimensions with an `aggregation`, which are calculated from many rows. See `DimensionAggregation`."""

from __future__ import annotations

import logging
from typing import Optional

from ehat_semantic_interfaces.protocols import Entity, SemanticModel
from ehat_semantic_interfaces.type_enums import EntityType

logger = logging.getLogger(__name__)


def find_foreign_entity(semantic_model: SemanticModel, entity_name: str) -> Optional[Entity]:
    """Return the foreign entity with this name in queries, which is the role if it has one."""
    for entity in semantic_model.entities:
        if entity.type is EntityType.FOREIGN and entity.reference.element_name == entity_name.lower():
            return entity
    return None


def find_row_key(semantic_model: SemanticModel) -> Optional[Entity]:
    """Return an entity that is different for each row, or None if the semantic model doesn't have one."""
    for entity_type in (EntityType.PRIMARY, EntityType.UNIQUE):
        for entity in semantic_model.entities:
            if entity.type is entity_type:
                return entity
    return None


def find_reason_for_many_versions(semantic_model: SemanticModel) -> Optional[str]:
    """Say why the rows that belong to an entity depend on a date or a partition, and not only on the entity."""
    if semantic_model.has_validity_dimensions:
        return "has rows that are only valid for a period"
    if any(dimension.is_partition for dimension in semantic_model.dimensions):
        return "has partitions"
    return None
