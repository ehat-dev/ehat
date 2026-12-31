from __future__ import annotations

import logging
from typing import Any, Optional

from ehat_pydantic_shim import Extra, StrictStr, validator
from ehat_semantic_interfaces.implementations.base import FrozenBaseModel
from ehat_semantic_interfaces.protocols.entity import Entity
from ehat_semantic_interfaces.protocols.semantic_model import SemanticModel
from ehat_semantic_interfaces.references import EntityReference

logger = logging.getLogger(__name__)

# Settings that only ehat knows are in this key of `config.meta`, so that dbt accepts the same YAML.
EHAT_SETTINGS_META_KEY = "ehat"


class EntityEhatSettings(FrozenBaseModel):
    """The settings in `config.meta.ehat` of an entity."""

    class Config:
        """Reject unknown keys, as a typo would change joins without a notice."""

        extra = Extra.forbid

    # The entity in other semantic models that a foreign entity joins to. e.g. `user` for an entity named `buyer`.
    target_entity: Optional[StrictStr] = None

    @validator("target_entity", pre=True)
    @classmethod
    def _check_target_entity_is_set(cls, value: Any) -> Any:  # type: ignore[misc]
        """Only runs if the key is present, so `target_entity:` without a value is an error as well."""
        if value is None or value == "":
            raise ValueError("the name of the target entity is empty")
        return value

    @staticmethod
    def from_entity(entity: Entity, semantic_model: SemanticModel) -> EntityEhatSettings:
        """Read the settings of the given entity in the semantic model. Raises a `ValueError` if they're invalid.

        When loading YAML, an entity without its own value for a key in `meta` gets the one from the semantic model. The
        settings of a semantic model aren't settings of its entities, so those are ignored here.
        """
        if entity.config is None or EHAT_SETTINGS_META_KEY not in entity.config.meta:
            return EntityEhatSettings()
        settings = entity.config.meta[EHAT_SETTINGS_META_KEY]
        model_meta = semantic_model.config.meta if semantic_model.config is not None else {}
        if EHAT_SETTINGS_META_KEY in model_meta and settings == model_meta[EHAT_SETTINGS_META_KEY]:
            return EntityEhatSettings()
        # `parse_obj` accepts values such as `[]` or a list of pairs, and has an unclear error for `ehat:` without a value.
        if not isinstance(settings, dict):
            raise ValueError(f"expected a mapping, but got {settings!r}")
        return EntityEhatSettings.parse_obj(settings)


def has_target_entity_setting(semantic_model: SemanticModel) -> bool:
    """Return whether the semantic model itself has a `target_entity`, which only an entity can have."""
    settings = semantic_model.config.meta.get(EHAT_SETTINGS_META_KEY) if semantic_model.config is not None else None
    return isinstance(settings, dict) and "target_entity" in settings


def joined_entity_reference(entity: Entity, semantic_model: SemanticModel) -> EntityReference:
    """Return the entity to look for in another semantic model when joining on the given one in `semantic_model`.

    This is an entity with the same name unless `target_entity` is set. As names of entities are converted to lowercase
    when loading a manifest, the target is as well.
    """
    target_entity = EntityEhatSettings.from_entity(entity, semantic_model).target_entity
    return entity.reference if target_entity is None else EntityReference(element_name=target_entity.lower())
