from __future__ import annotations

import logging
from typing import Callable, Generic, List, Optional, Sequence

from ehat_semantic_interfaces.implementations.ehat_settings import (
    EntityEhatSettings,
    has_target_entity_setting,
    joined_entity_reference,
)
from ehat_semantic_interfaces.protocols import Entity, SemanticManifestT, SemanticModel
from ehat_semantic_interfaces.references import SemanticModelElementReference, SemanticModelReference
from ehat_semantic_interfaces.type_enums import EntityType
from ehat_semantic_interfaces.validations.validator_helpers import (
    FileContext,
    SemanticManifestValidationRule,
    SemanticModelContext,
    SemanticModelElementContext,
    SemanticModelElementType,
    ValidationError,
    ValidationIssue,
    validate_safely,
)

logger = logging.getLogger(__name__)


class NaturalEntityConfigurationRule(SemanticManifestValidationRule[SemanticManifestT], Generic[SemanticManifestT]):
    """Ensures that entities marked as EntityType.NATURAL are configured correctly."""

    @staticmethod
    @validate_safely(
        whats_being_done=(
            "checking that each semantic model has no more than one natural entity, and that "
            "natural entities are used in the appropriate contexts"
        )
    )
    def _validate_semantic_model_natural_entities(semantic_model: SemanticModel) -> Sequence[ValidationIssue]:
        issues: List[ValidationIssue] = []
        context = SemanticModelContext(
            file_context=FileContext.from_metadata(metadata=semantic_model.metadata),
            semantic_model=SemanticModelReference(semantic_model_name=semantic_model.name),
        )

        natural_entity_names = set(
            [entity.name for entity in semantic_model.entities if entity.type is EntityType.NATURAL]
        )
        if len(natural_entity_names) > 1:
            error = ValidationError(
                context=context,
                message=f"Semantic models can have at most one natural entity, but semantic model "
                f"`{semantic_model.name}` has {len(natural_entity_names)} distinct natural entities set! "
                f"{natural_entity_names}.",
            )
            issues.append(error)
        if natural_entity_names and not [dim for dim in semantic_model.dimensions if dim.validity_params]:
            error = ValidationError(
                context=context,
                message=f"The use of `natural` entities is currently supported only in conjunction with a validity "
                f"window defined in the set of time dimensions associated with the semantic model. Semantic model "
                f"`{semantic_model.name}` uses a natural entity ({natural_entity_names}) but does not define a "
                f"validity window!",
            )
            issues.append(error)

        return issues

    @staticmethod
    @validate_safely(whats_being_done="checking that entities marked as EntityType.NATURAL are properly configured")
    def validate_manifest(semantic_manifest: SemanticManifestT) -> Sequence[ValidationIssue]:
        """Validate entities marked as EntityType.NATURAL."""
        issues: List[ValidationIssue] = []
        for semantic_model in semantic_manifest.semantic_models:
            issues += NaturalEntityConfigurationRule._validate_semantic_model_natural_entities(
                semantic_model=semantic_model
            )

        return issues


class EntityEhatSettingsRule(SemanticManifestValidationRule[SemanticManifestT], Generic[SemanticManifestT]):
    """Checks the settings in `config.meta.ehat` of entities.

    All entities with the same name have to join to the same entity if one of them has a `target_entity`. Queries only use
    the name, so values for different things would be combined otherwise. e.g. the orders of a `buyer` that is a user, and
    the refunds of a `buyer` that is a company.
    """

    @staticmethod
    def _find_problem(
        entity: Entity, semantic_model: SemanticModel, semantic_models: Sequence[SemanticModel]
    ) -> Optional[str]:
        try:
            target_entity = EntityEhatSettings.from_entity(entity, semantic_model).target_entity
        except ValueError as e:
            return f"has invalid settings in `config.meta.ehat`: {e}"

        if target_entity is None:
            return None
        if entity.type is not EntityType.FOREIGN:
            return f"has the type `{entity.type.value}`, but only a foreign entity can have a `target_entity`."
        # A `primary_entity` of a semantic model doesn't count since there is no column to join on.
        if not any(
            other_entity.reference == joined_entity_reference(entity, semantic_model)
            and other_entity.is_linkable_entity_type
            for other_model in semantic_models
            if other_model.name != semantic_model.name
            for other_entity in other_model.entities
        ):
            return (
                f"has the `target_entity` `{target_entity}`, but no other semantic model has a primary, unique or natural "
                f"entity with that name."
            )
        return None

    @staticmethod
    def _find_conflict(
        entity: Entity, semantic_model: SemanticModel, semantic_models: Sequence[SemanticModel]
    ) -> Optional[str]:
        """Find another entity with the same name that joins to a different one. Needs valid settings in all entities."""
        if EntityEhatSettings.from_entity(entity, semantic_model).target_entity is None:
            return None
        joined_entity = joined_entity_reference(entity, semantic_model)
        for other_model in semantic_models:
            other_joined_entities = {
                joined_entity_reference(other_entity, other_model)
                for other_entity in other_model.entities
                if other_entity.reference == entity.reference
            }
            # A `primary_entity` doesn't have a column, but it's in the names of the dimensions. e.g. `buyer__country`.
            if other_model.primary_entity_reference == entity.reference:
                other_joined_entities.add(entity.reference)
            for other_joined_entity in other_joined_entities - {joined_entity}:
                return (
                    f"joins to `{joined_entity.element_name}`, but in semantic model `{other_model.name}` it's "
                    f"`{other_joined_entity.element_name}`. Entities with the same name have to be the same thing."
                )
        return None

    @staticmethod
    @validate_safely(whats_being_done="checking the ehat settings of entities")
    def validate_manifest(semantic_manifest: SemanticManifestT) -> Sequence[ValidationIssue]:  # noqa: D102
        issues: List[ValidationIssue] = [
            ValidationError(
                context=SemanticModelContext(
                    file_context=FileContext.from_metadata(metadata=semantic_model.metadata),
                    semantic_model=SemanticModelReference(semantic_model_name=semantic_model.name),
                ),
                message=f"Semantic model `{semantic_model.name}` has a `target_entity` in `config.meta.ehat`, but only an "
                f"entity can have one.",
            )
            for semantic_model in semantic_manifest.semantic_models
            if has_target_entity_setting(semantic_model)
        ]
        issues.extend(
            EntityEhatSettingsRule._create_entity_errors(semantic_manifest, EntityEhatSettingsRule._find_problem)
        )
        if len(issues) == 0:
            issues.extend(
                EntityEhatSettingsRule._create_entity_errors(semantic_manifest, EntityEhatSettingsRule._find_conflict)
            )
        return issues

    @staticmethod
    def _create_entity_errors(
        semantic_manifest: SemanticManifestT,
        find_problem: Callable[[Entity, SemanticModel, Sequence[SemanticModel]], Optional[str]],
    ) -> Sequence[ValidationIssue]:
        issues: List[ValidationIssue] = []
        for semantic_model in semantic_manifest.semantic_models:
            for entity in semantic_model.entities:
                problem = find_problem(entity, semantic_model, semantic_manifest.semantic_models)
                if problem is not None:
                    issues.append(
                        ValidationError(
                            context=SemanticModelElementContext(
                                file_context=FileContext.from_metadata(metadata=semantic_model.metadata),
                                semantic_model_element=SemanticModelElementReference(
                                    semantic_model_name=semantic_model.name, element_name=entity.name
                                ),
                                element_type=SemanticModelElementType.ENTITY,
                            ),
                            message=f"Entity `{entity.name}` in semantic model `{semantic_model.name}` {problem}",
                        )
                    )
        return issues
