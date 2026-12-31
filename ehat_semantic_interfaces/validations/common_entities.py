from __future__ import annotations

from typing import Dict, Generic, List, Optional, Sequence, Set

from ehat_semantic_interfaces.implementations.ehat_settings import joined_entity_reference
from ehat_semantic_interfaces.protocols import Entity, SemanticManifestT, SemanticModel
from ehat_semantic_interfaces.references import (
    EntityReference,
    SemanticModelElementReference,
)
from ehat_semantic_interfaces.validations.validator_helpers import (
    FileContext,
    SemanticManifestValidationRule,
    SemanticModelElementContext,
    SemanticModelElementType,
    ValidationIssue,
    ValidationWarning,
    validate_safely,
)


class CommonEntitysRule(SemanticManifestValidationRule[SemanticManifestT], Generic[SemanticManifestT]):
    """Checks that entities exist on more than one semantic model."""

    @staticmethod
    def _find_joined_entity(entity: Entity, semantic_model: SemanticModel) -> Optional[EntityReference]:
        """Returns None if the settings of the entity are invalid, as `EntityEhatSettingsRule` reports that."""
        try:
            return joined_entity_reference(entity, semantic_model)
        except ValueError:
            return None

    @staticmethod
    def _map_semantic_model_entities(semantic_models: Sequence[SemanticModel]) -> Dict[EntityReference, Set[str]]:
        """Map each entity to the semantic models that have it, either by its name or as the target of a join."""
        entities_to_semantic_models: Dict[EntityReference, Set[str]] = {}
        for semantic_model in semantic_models or []:
            for entity in semantic_model.entities or []:
                joined_entity = CommonEntitysRule._find_joined_entity(entity, semantic_model)
                if joined_entity is None:
                    continue
                if joined_entity in entities_to_semantic_models:
                    entities_to_semantic_models[joined_entity].add(semantic_model.name)
                else:
                    entities_to_semantic_models[joined_entity] = {semantic_model.name}
        return entities_to_semantic_models

    @staticmethod
    @validate_safely(whats_being_done="checking entity exists on more than one semantic model")
    def _check_entity(
        entity: Entity,
        semantic_model: SemanticModel,
        entities_to_semantic_models: Dict[EntityReference, Set[str]],
    ) -> Sequence[ValidationIssue]:
        issues: List[ValidationIssue] = []
        # If the entity is the dict and if the set of semantic models minus this semantic model is empty,
        # then we warn the user that their entity will be unused in joins
        joined_entity = CommonEntitysRule._find_joined_entity(entity, semantic_model)
        if (
            joined_entity is not None
            and joined_entity in entities_to_semantic_models
            and len(entities_to_semantic_models[joined_entity].difference({semantic_model.name})) == 0
        ):
            issues.append(
                ValidationWarning(
                    context=SemanticModelElementContext(
                        file_context=FileContext.from_metadata(metadata=semantic_model.metadata),
                        semantic_model_element=SemanticModelElementReference(
                            semantic_model_name=semantic_model.name, element_name=entity.name
                        ),
                        element_type=SemanticModelElementType.ENTITY,
                    ),
                    message=f"Entity `{entity.reference.element_name}` "
                    f"only found in one semantic model `{semantic_model.name}` "
                    f"which means it will be unused in joins.",
                )
            )
        return issues

    @staticmethod
    @validate_safely(whats_being_done="running model validation warning if entities are only one one semantic model")
    def validate_manifest(semantic_manifest: SemanticManifestT) -> Sequence[ValidationIssue]:
        """Issues a warning for any entity that is associated with only one semantic_model."""
        issues: List[ValidationIssue] = []

        entities_to_semantic_models = CommonEntitysRule._map_semantic_model_entities(semantic_manifest.semantic_models)
        for semantic_model in semantic_manifest.semantic_models or []:
            for entity in semantic_model.entities or []:
                issues.extend(
                    CommonEntitysRule._check_entity(
                        entity=entity,
                        semantic_model=semantic_model,
                        entities_to_semantic_models=entities_to_semantic_models,
                    )
                )

        return issues
