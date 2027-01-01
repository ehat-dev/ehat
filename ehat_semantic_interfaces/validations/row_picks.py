from __future__ import annotations

import logging
from typing import Dict, Generic, List, Optional, Sequence

from ehat_semantic_interfaces.naming.keywords import DUNDER
from ehat_semantic_interfaces.protocols import Entity, RowPick, SemanticManifest, SemanticManifestT, SemanticModel
from ehat_semantic_interfaces.references import SemanticModelElementReference
from ehat_semantic_interfaces.type_enums import EntityType
from ehat_semantic_interfaces.validations.unique_valid_name import UniqueAndValidNameRule
from ehat_semantic_interfaces.validations.validator_helpers import (
    FileContext,
    SemanticManifestValidationRule,
    SemanticModelElementContext,
    SemanticModelElementType,
    ValidationError,
    ValidationIssue,
    validate_safely,
)

logger = logging.getLogger(__name__)


class RowPickRule(SemanticManifestValidationRule[SemanticManifestT], Generic[SemanticManifestT]):
    """Checks `pick_one` of entities.

    The fields in `where` aren't checked here, as that needs to parse SQL. `PickedModel` does that.
    """

    @staticmethod
    def _find_problem(row_pick: RowPick, entity: Entity, semantic_model: SemanticModel) -> Optional[str]:
        """Check everything that only depends on the semantic model with the rows."""
        if entity.type in (EntityType.PRIMARY, EntityType.UNIQUE):
            return (
                f"`{semantic_model.name}` already has one row for each `{entity.name}`, so there is nothing to pick "
                f"for `{row_pick.name}`."
            )
        if entity.type is not EntityType.FOREIGN:
            return f"`{entity.name}` has the type `{entity.type.value}`, but only a foreign entity can have `pick_one`."
        if UniqueAndValidNameRule.check_valid_name(row_pick.name):
            return f"`{row_pick.name}` in `pick_one` isn't a valid name."
        if row_pick.name in {dimension.name for dimension in semantic_model.dimensions}:
            return f"`{row_pick.name}` in `pick_one` is also a field of `{semantic_model.name}`. Use another name."
        if semantic_model.has_validity_dimensions:
            return f"`pick_one` can't be used, as `{semantic_model.name}` has rows that are only valid for a period."
        if len(semantic_model.partitions) > 0:
            return f"`pick_one` can't be used, as `{semantic_model.name}` has partitions."

        if row_pick.max_by is not None and row_pick.min_by is not None:
            return f"`{row_pick.name}` has `max_by` and `min_by`. Keep one."
        order_field_name = row_pick.max_by or row_pick.min_by
        if order_field_name is None:
            rows = f"`{semantic_model.name}`" + (f" where `{row_pick.where}`" if row_pick.where is not None else "")
            return f"`{row_pick.name}` needs `max_by` or `min_by`, to choose if one `{entity.name}` has several {rows}."
        field_names = [
            name
            for name in (
                *(dimension.name for dimension in semantic_model.dimensions),
                *(other.reference.element_name for other in semantic_model.entities),
            )
            # See `PickedModel.semantic_model` for why the second one isn't a field.
            if name not in (entity.reference.element_name, entity.name)
        ]
        if order_field_name not in field_names:
            return f"`{order_field_name}` isn't a field of `{semantic_model.name}`. Fields: {', '.join(field_names)}."
        if not any(other.type in (EntityType.PRIMARY, EntityType.UNIQUE) for other in semantic_model.entities):
            return (
                f"`{semantic_model.name}` needs a primary or unique entity with a column, to break ties in "
                f"`{row_pick.name}`."
            )
        return None

    @staticmethod
    def _find_name_problem(row_pick: RowPick, entity: Entity, semantic_manifest: SemanticManifest) -> Optional[str]:
        """Check that nothing else has the name. e.g. `order__latest_shipment` or `latest_shipment__status`."""
        for other_model in semantic_manifest.semantic_models:
            entity_names = {other_entity.reference.element_name for other_entity in other_model.entities}
            if other_model.primary_entity is not None:
                entity_names.add(other_model.primary_entity)
            if row_pick.name in entity_names:
                return f"`{row_pick.name}` can't be used in `pick_one`, as it's an entity in `{other_model.name}`."

            # The name of the entity without the role, since an order of a `buyer` is also one of a `user`.
            linked_entities = tuple(other for other in other_model.entities if other.name == entity.name)
            other_names = {
                *(
                    other.related_name or other_model.name
                    for other in linked_entities
                    if other.type is EntityType.FOREIGN
                )
            }
            if other_model.primary_entity == entity.name or any(
                other.type is not EntityType.FOREIGN for other in linked_entities
            ):
                other_names.update(dimension.name for dimension in other_model.dimensions)
            if row_pick.name in other_names:
                return f"`{entity.name}{DUNDER}{row_pick.name}` is already defined in `{other_model.name}`."
        for time_spine in semantic_manifest.project_configuration.time_spines:
            if row_pick.name in {granularity.name for granularity in time_spine.custom_granularities}:
                return f"`{row_pick.name}` can't be used in `pick_one`, as it's a custom granularity."
        return None

    @staticmethod
    @validate_safely(whats_being_done="checking `pick_one` of entities")
    def validate_manifest(semantic_manifest: SemanticManifestT) -> Sequence[ValidationIssue]:  # noqa: D102
        issues: List[ValidationIssue] = []
        query_name_to_model_name: Dict[str, str] = {}
        for semantic_model in semantic_manifest.semantic_models:
            for entity in semantic_model.entities:
                for row_pick in entity.pick_one:
                    problem = RowPickRule._find_problem(
                        row_pick, entity, semantic_model
                    ) or RowPickRule._find_name_problem(row_pick, entity, semantic_manifest)
                    query_name = f"{entity.name}{DUNDER}{row_pick.name}"
                    if problem is None and query_name in query_name_to_model_name:
                        problem = f"`{query_name}` is already defined in `{query_name_to_model_name[query_name]}`."
                    query_name_to_model_name.setdefault(query_name, semantic_model.name)
                    if problem is not None:
                        issues.append(
                            ValidationError(
                                context=SemanticModelElementContext(
                                    file_context=FileContext.from_metadata(metadata=semantic_model.metadata),
                                    semantic_model_element=SemanticModelElementReference(
                                        semantic_model_name=semantic_model.name,
                                        element_name=entity.reference.element_name,
                                    ),
                                    element_type=SemanticModelElementType.ENTITY,
                                ),
                                message=problem,
                            )
                        )
        return issues
