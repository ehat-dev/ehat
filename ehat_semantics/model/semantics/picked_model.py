from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Optional, Tuple

from ehat_semantics.errors.error_classes import InvalidSemanticModelError
from ehat_semantics.sql.field_condition import FieldCondition, FieldConditionError, parse_field_condition

from ehat_semantic_interfaces.implementations.elements.dimension import PydanticDimension
from ehat_semantic_interfaces.implementations.elements.entity import PydanticEntity
from ehat_semantic_interfaces.implementations.semantic_model import PydanticSemanticModel
from ehat_semantic_interfaces.naming.keywords import DUNDER
from ehat_semantic_interfaces.protocols import Entity, RowPick, SemanticModel
from ehat_semantic_interfaces.references import EntityReference, SemanticModelReference
from ehat_semantic_interfaces.type_enums import DimensionType, EntityType

logger = logging.getLogger(__name__)

# e.g. `NOT EXISTS(shipment__damages)`
_EXISTS = re.compile(r"\bEXISTS\s*\(", re.IGNORECASE)


@dataclass(frozen=True)
class PickedModel:
    """A semantic model that isn't in the manifest, with one row of another one for each value of a foreign entity.

    e.g. the latest shipment of each order, for `{name: latest_shipment, max_by: shipped_at}` in `pick_one`. As there is
    only one row for an order, the semantic model can be joined like any other one.
    """

    # Has the joined entity, e.g. `order`, and all other fields as dimensions. The other entities, e.g. `carrier`, are also
    # dimensions, so that nothing is joined through a picked row.
    semantic_model: SemanticModel
    # The semantic model that has all rows, e.g. `shipments`.
    source_model_reference: SemanticModelReference
    # The entity in it that has `pick_one`. With a role, it isn't the same as `joined_entity`.
    source_entity_reference: EntityReference
    # e.g. `order` and `latest_shipment`. In queries, those are before the name of the field.
    joined_entity: EntityReference
    pick_reference: EntityReference
    # The row that is first by this field is picked. The columns in `key_exprs` break ties.
    order_field_name: str
    key_exprs: Tuple[str, ...]
    descending: bool
    # Only rows that meet this condition can be picked.
    condition: Optional[FieldCondition]

    @property
    def dunder_name(self) -> str:
        """e.g. `order__latest_shipment`."""
        return DUNDER.join((self.joined_entity.element_name, self.pick_reference.element_name))

    @property
    def used_field_names(self) -> Sequence[str]:
        """The fields that decide which row is picked."""
        return (self.order_field_name, *(self.condition.field_names if self.condition is not None else ()))

    @staticmethod
    def create_for_models(semantic_models: Sequence[SemanticModel]) -> Sequence[PickedModel]:
        """Return the picked models for each `pick_one` in the semantic models."""
        return tuple(
            PickedModel._create(semantic_model, entity, row_pick)
            for semantic_model in semantic_models
            for entity in semantic_model.entities
            for row_pick in entity.pick_one
        )

    @staticmethod
    def _create(source_model: SemanticModel, entity: Entity, row_pick: RowPick) -> PickedModel:
        other_entities = tuple(other for other in source_model.entities if other.reference != entity.reference)
        dimensions = tuple(
            dimension
            for dimension in (
                *source_model.dimensions,
                *(
                    PydanticDimension(
                        name=other.reference.element_name,
                        description=other.description,
                        type=DimensionType.CATEGORICAL,
                        expr=other.expr or other.name,
                        label=other.label,
                    )
                    for other in other_entities
                ),
            )
            # A name in a query can't have the same part twice. This is for semantic models that link to themselves, e.g.
            # `user__latest_referral__user`.
            if dimension.name != entity.name
        )
        field_names = tuple(dimension.name for dimension in dimensions)

        condition = None
        if row_pick.where is not None:
            try:
                condition = parse_field_condition(row_pick.where, field_names)
            except FieldConditionError as e:
                raise InvalidSemanticModelError(
                    f"In `where: {row_pick.where}` of `{row_pick.name}` in semantic model `{source_model.name}`: {e}\n"
                    f"The fields are: {', '.join(field_names)}."
                    + (
                        f"\nTo use an EXISTS, define a categorical dimension with it in `{source_model.name}`, and use the "
                        f"dimension in `where`."
                        if _EXISTS.search(row_pick.where) is not None
                        else ""
                    )
                ) from e

        order_field_name = row_pick.max_by or row_pick.min_by
        if order_field_name is None or order_field_name not in field_names:
            raise InvalidSemanticModelError(
                f"`{row_pick.name}` in semantic model `{source_model.name}` needs a field of it in `max_by` or `min_by`."
            )
        return PickedModel(
            semantic_model=PydanticSemanticModel(
                # Names in a manifest can't have two underscores, so this one can't be taken.
                name=DUNDER.join((entity.name, row_pick.name)),
                node_relation=source_model.node_relation,
                primary_entity=row_pick.name,
                entities=(PydanticEntity(name=entity.name, type=EntityType.UNIQUE, expr=entity.expr or entity.name),),
                dimensions=dimensions,
            ),
            source_model_reference=source_model.reference,
            source_entity_reference=entity.reference,
            joined_entity=EntityReference(entity.name),
            pick_reference=EntityReference(row_pick.name),
            order_field_name=order_field_name,
            key_exprs=tuple(PickedModel._find_key_exprs(other_entities)),
            descending=row_pick.max_by is not None,
            condition=condition,
        )

    @staticmethod
    def _find_key_exprs(entities: Iterable[Entity]) -> Sequence[str]:
        """Return the columns that are different for each row."""
        type_to_exprs = {
            entity_type: tuple(
                entity.expr or entity.name
                for entity in sorted(entities, key=lambda entity: entity.reference.element_name)
                if entity.type is entity_type
            )
            for entity_type in (EntityType.PRIMARY, EntityType.UNIQUE)
        }
        return type_to_exprs[EntityType.PRIMARY] or type_to_exprs[EntityType.UNIQUE]
