from __future__ import annotations

from typing import Dict

import pytest
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from ehat_semantics.model.semantics.semantic_model_join_evaluator import (
    SemanticModelJoinEvaluator,
)

from ehat_semantic_interfaces.entity_joins import is_valid_entity_join
from ehat_semantic_interfaces.implementations.elements.dimension import (
    PydanticDimension,
    PydanticDimensionTypeParams,
    PydanticDimensionValidityParams,
)
from ehat_semantic_interfaces.implementations.elements.entity import PydanticEntity
from ehat_semantic_interfaces.implementations.node_relation import PydanticNodeRelation
from ehat_semantic_interfaces.implementations.semantic_model import PydanticSemanticModel
from ehat_semantic_interfaces.protocols.entity import EntityType
from ehat_semantic_interfaces.references import EntityReference, SemanticModelReference
from ehat_semantic_interfaces.type_enums import DimensionType, TimeGranularity


@pytest.mark.parametrize("right_has_validity_window", (False, True))
def test_valid_entity_joins(right_has_validity_window: bool) -> None:
    """Checks each pair of entity types for joining to a semantic model with or without a validity window."""

    def _create_model(name: str, entity_type: EntityType, has_validity_window: bool) -> PydanticSemanticModel:
        dimensions = (
            PydanticDimension(
                name="valid_from",
                type=DimensionType.TIME,
                type_params=PydanticDimensionTypeParams(
                    time_granularity=TimeGranularity.DAY,
                    validity_params=PydanticDimensionValidityParams(is_start=True),
                ),
            ),
        )
        return PydanticSemanticModel(
            name=name,
            node_relation=PydanticNodeRelation(schema_name="some_schema", alias=name),
            entities=(PydanticEntity(name="user", type=entity_type),),
            dimensions=dimensions if has_validity_window else (),
        )

    valid_joins = set()
    for left_type in EntityType:
        for right_type in EntityType:
            left_model = _create_model("left", left_type, has_validity_window=False)
            right_model = _create_model("right", right_type, has_validity_window=right_has_validity_window)
            if is_valid_entity_join(left_model, left_model.entities[0], right_model, right_model.entities[0]):
                valid_joins.add((left_type, right_type))

    expected_joins = {
        (left_type, right_type)
        for left_type in (EntityType.FOREIGN, EntityType.NATURAL, EntityType.PRIMARY, EntityType.UNIQUE)
        for right_type in (EntityType.PRIMARY, EntityType.UNIQUE)
    }
    if right_has_validity_window:
        expected_joins.update(
            (left_type, EntityType.NATURAL) for left_type in (EntityType.FOREIGN, EntityType.PRIMARY, EntityType.UNIQUE)
        )
    assert valid_joins == expected_joins


def __get_simple_model_user_semantic_model_references_by_type(
    semantic_manifest_lookup: SemanticManifestLookup,
) -> Dict[EntityType, SemanticModelReference]:
    """Helper to get a set of semantic models with the `user` identifier organized by identifier type."""
    foreign_user_semantic_model = semantic_manifest_lookup.semantic_model_lookup.get_by_reference(
        SemanticModelReference("listings_latest")
    )
    primary_user_semantic_model = semantic_manifest_lookup.semantic_model_lookup.get_by_reference(
        SemanticModelReference("users_latest")
    )
    unique_user_semantic_model = semantic_manifest_lookup.semantic_model_lookup.get_by_reference(
        SemanticModelReference("companies")
    )

    assert foreign_user_semantic_model, "Could not find `listings_latest` semantic model in simple model!"
    assert primary_user_semantic_model, "Could not find `users_latest` semantic model in simple model!"
    assert unique_user_semantic_model, "Could not find `companies` semantic model in simple model!"

    return {
        EntityType.FOREIGN: foreign_user_semantic_model.reference,
        EntityType.PRIMARY: primary_user_semantic_model.reference,
        EntityType.UNIQUE: unique_user_semantic_model.reference,
    }


def test_distinct_target_semantic_model_join_validation(
    simple_semantic_manifest_lookup: SemanticManifestLookup,
) -> None:
    """Tests semantic model join validation to a PRIMARY or UNIQUE entity.

    PRIMARY and UNIQUE entity targets should be valid for any join at the semantic model level because they both
    represent entity columns with distinct value sets, and as such there is no risk of inadvertent fanout joins.
    """
    semantic_model_references = __get_simple_model_user_semantic_model_references_by_type(
        simple_semantic_manifest_lookup
    )
    user_entity_reference = EntityReference(element_name="user")
    join_evaluator = SemanticModelJoinEvaluator(
        semantic_model_lookup=simple_semantic_manifest_lookup.semantic_model_lookup
    )

    foreign_primary = join_evaluator.is_valid_semantic_model_join(
        left_semantic_model_reference=semantic_model_references[EntityType.FOREIGN],
        right_semantic_model_reference=semantic_model_references[EntityType.PRIMARY],
        on_entity_reference=user_entity_reference,
    )
    primary_primary = join_evaluator.is_valid_semantic_model_join(
        left_semantic_model_reference=semantic_model_references[EntityType.PRIMARY],
        right_semantic_model_reference=semantic_model_references[EntityType.PRIMARY],
        on_entity_reference=user_entity_reference,
    )
    unique_primary = join_evaluator.is_valid_semantic_model_join(
        left_semantic_model_reference=semantic_model_references[EntityType.UNIQUE],
        right_semantic_model_reference=semantic_model_references[EntityType.PRIMARY],
        on_entity_reference=user_entity_reference,
    )
    foreign_unique = join_evaluator.is_valid_semantic_model_join(
        left_semantic_model_reference=semantic_model_references[EntityType.FOREIGN],
        right_semantic_model_reference=semantic_model_references[EntityType.UNIQUE],
        on_entity_reference=user_entity_reference,
    )
    primary_unique = join_evaluator.is_valid_semantic_model_join(
        left_semantic_model_reference=semantic_model_references[EntityType.PRIMARY],
        right_semantic_model_reference=semantic_model_references[EntityType.UNIQUE],
        on_entity_reference=user_entity_reference,
    )
    unique_unique = join_evaluator.is_valid_semantic_model_join(
        left_semantic_model_reference=semantic_model_references[EntityType.UNIQUE],
        right_semantic_model_reference=semantic_model_references[EntityType.UNIQUE],
        on_entity_reference=user_entity_reference,
    )

    results = {
        "foreign to primary": foreign_primary,
        "primary to primary": primary_primary,
        "unique to primary": unique_primary,
        "foreign to unique": foreign_unique,
        "primary to unique": primary_unique,
        "unique to unique": unique_unique,
    }
    assert all(results.values()), (
        f"All semantic model level join types for primary and unique targets should be valid, but we found "
        f"at least one that was not! Incorrectly failing types: {[k for k,v in results.items() if not v]}."
    )


def test_foreign_target_semantic_model_join_validation(simple_semantic_manifest_lookup: SemanticManifestLookup) -> None:
    """Tests semantic model join validation to FOREIGN entity types.

    These should all fail by default, as fanout joins are not supported
    """
    semantic_model_references = __get_simple_model_user_semantic_model_references_by_type(
        simple_semantic_manifest_lookup
    )
    user_entity_reference = EntityReference(element_name="user")
    join_evaluator = SemanticModelJoinEvaluator(
        semantic_model_lookup=simple_semantic_manifest_lookup.semantic_model_lookup
    )

    foreign_foreign = join_evaluator.is_valid_semantic_model_join(
        left_semantic_model_reference=semantic_model_references[EntityType.FOREIGN],
        right_semantic_model_reference=semantic_model_references[EntityType.FOREIGN],
        on_entity_reference=user_entity_reference,
    )
    primary_foreign = join_evaluator.is_valid_semantic_model_join(
        left_semantic_model_reference=semantic_model_references[EntityType.PRIMARY],
        right_semantic_model_reference=semantic_model_references[EntityType.FOREIGN],
        on_entity_reference=user_entity_reference,
    )
    unique_foreign = join_evaluator.is_valid_semantic_model_join(
        left_semantic_model_reference=semantic_model_references[EntityType.UNIQUE],
        right_semantic_model_reference=semantic_model_references[EntityType.FOREIGN],
        on_entity_reference=user_entity_reference,
    )

    results = {
        "foreign to foreign": foreign_foreign,
        "primary to foreign": primary_foreign,
        "unique to foreign": unique_foreign,
    }
    assert not any(results.values()), (
        f"All semantic model level joins against foreign targets should be invalid, but we found at least one "
        f"that was not! Incorrectly passing types: {[k for k,v in results.items() if v]}."
    )


def test_semantic_model_join_validation_on_missing_entity(
    simple_semantic_manifest_lookup: SemanticManifestLookup,
) -> None:
    """Tests semantic model join validation where the entity is missing from one or both semantic models."""
    primary_listing_semantic_model = simple_semantic_manifest_lookup.semantic_model_lookup.get_by_reference(
        SemanticModelReference("listings_latest")
    )
    assert primary_listing_semantic_model, "Could not find semantic model `listings_latest` in the simple model!"
    no_listing_semantic_model = simple_semantic_manifest_lookup.semantic_model_lookup.get_by_reference(
        SemanticModelReference("id_verifications")
    )
    assert no_listing_semantic_model, "Could not find semantic model `id_verifications` in the simple model!"
    listing_entity_reference = EntityReference(element_name="listing")
    join_evaluator = SemanticModelJoinEvaluator(
        semantic_model_lookup=simple_semantic_manifest_lookup.semantic_model_lookup
    )

    assert not join_evaluator.is_valid_semantic_model_join(
        left_semantic_model_reference=no_listing_semantic_model.reference,
        right_semantic_model_reference=primary_listing_semantic_model.reference,
        on_entity_reference=listing_entity_reference,
    ), (
        "Found valid join on `listing` involving the `id_verifications` semantic model, which does not include the "
        "`listing` entity!"
    )


def test_natural_entity_semantic_model_validation(scd_semantic_manifest_lookup: SemanticManifestLookup) -> None:
    """Tests semantic model validation for NATURAL target entity types.

    These tests rely on the scd_semantic_manifest_lookup, which makes extensive use of NATURAL key types.
    """
    natural_user_semantic_model = scd_semantic_manifest_lookup.semantic_model_lookup.get_by_reference(
        SemanticModelReference("primary_accounts")
    )
    primary_user_semantic_model = scd_semantic_manifest_lookup.semantic_model_lookup.get_by_reference(
        SemanticModelReference("users_latest")
    )
    foreign_user_semantic_model = scd_semantic_manifest_lookup.semantic_model_lookup.get_by_reference(
        SemanticModelReference("bookings_source")
    )
    unique_user_semantic_model = scd_semantic_manifest_lookup.semantic_model_lookup.get_by_reference(
        SemanticModelReference("companies")
    )
    user_entity_reference = EntityReference(element_name="user")
    join_evaluator = SemanticModelJoinEvaluator(
        semantic_model_lookup=scd_semantic_manifest_lookup.semantic_model_lookup
    )
    # Type refinement
    assert natural_user_semantic_model, "Could not find `primary_accounts` semantic model in scd model!"
    assert foreign_user_semantic_model, "Could not find `bookings_source` semantic model in scd model!"
    assert primary_user_semantic_model, "Could not find `users_latest` semantic model in scd model!"
    assert unique_user_semantic_model, "Could not find `companies` semantic model in scd model!"

    # Valid cases
    natural_primary = join_evaluator.is_valid_semantic_model_join(
        left_semantic_model_reference=natural_user_semantic_model.reference,
        right_semantic_model_reference=primary_user_semantic_model.reference,
        on_entity_reference=user_entity_reference,
    )
    natural_unique = join_evaluator.is_valid_semantic_model_join(
        left_semantic_model_reference=natural_user_semantic_model.reference,
        right_semantic_model_reference=unique_user_semantic_model.reference,
        on_entity_reference=user_entity_reference,
    )
    foreign_natural = join_evaluator.is_valid_semantic_model_join(
        left_semantic_model_reference=foreign_user_semantic_model.reference,
        right_semantic_model_reference=natural_user_semantic_model.reference,
        on_entity_reference=user_entity_reference,
    )
    primary_natural = join_evaluator.is_valid_semantic_model_join(
        left_semantic_model_reference=primary_user_semantic_model.reference,
        right_semantic_model_reference=natural_user_semantic_model.reference,
        on_entity_reference=user_entity_reference,
    )
    unique_natural = join_evaluator.is_valid_semantic_model_join(
        left_semantic_model_reference=unique_user_semantic_model.reference,
        right_semantic_model_reference=natural_user_semantic_model.reference,
        on_entity_reference=user_entity_reference,
    )
    # Invalid cases
    natural_foreign = join_evaluator.is_valid_semantic_model_join(
        left_semantic_model_reference=natural_user_semantic_model.reference,
        right_semantic_model_reference=foreign_user_semantic_model.reference,
        on_entity_reference=user_entity_reference,
    )
    natural_natural = join_evaluator.is_valid_semantic_model_join(
        left_semantic_model_reference=natural_user_semantic_model.reference,
        right_semantic_model_reference=natural_user_semantic_model.reference,
        on_entity_reference=user_entity_reference,
    )

    valid_joins = {
        "natural to primary": natural_primary,
        "natural to unique": natural_unique,
        "foreign to natural": foreign_natural,
        "primary to natural": primary_natural,
        "unique to natural": unique_natural,
    }
    invalid_joins = {
        "natural to foreign": natural_foreign,
        "natural to natural": natural_natural,
    }
    assert all(valid_joins.values()) and not any(invalid_joins.values()), (
        f"Found unexpected join validator results when validating joins involving natural key comparisons! Valid "
        f"joins marked invalid: {[k for k,v in valid_joins.items() if not v]}. Invalid joins marked valid: "
        f"{[k for k, v in invalid_joins.items() if v]}."
    )
