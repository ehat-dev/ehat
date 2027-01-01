from __future__ import annotations

import itertools
import logging
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import Optional, Tuple

from ehat_semantics.model.semantics.linkable_element_set_base import AnnotatedSpec
from ehat_semantics.model.semantics.picked_model import PickedModel
from ehat_semantics.model.semantics.semantic_model_helper import SemanticModelHelper
from ehat_semantics.model.semantics.semantic_model_join_evaluator import SemanticModelJoinEvaluator
from ehat_semantics.model.semantics.semantic_model_lookup import SemanticModelLookup
from ehat_semantics.specs.dimension_spec import DimensionSpec
from ehat_semantics.specs.entity_spec import EntitySpec
from ehat_semantics.specs.instance_spec import InstanceSpec
from ehat_semantics.specs.patterns.spec_pattern import SpecPattern
from ehat_semantics.specs.time_dimension_spec import TimeDimensionSpec
from ehat_semantics.time.granularity import ExpandedTimeGranularity

from ehat_semantic_interfaces.dataclass_serialization import SerializableDataclass
from ehat_semantic_interfaces.naming.keywords import DUNDER
from ehat_semantic_interfaces.protocols import SemanticModel
from ehat_semantic_interfaces.references import (
    EntityReference,
    SemanticModelElementReference,
    SemanticModelReference,
)
from ehat_semantic_interfaces.type_enums import DatePart, DimensionType, EntityType, TimeGranularity

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CollectionField(SerializableDataclass):
    """A field that has one value for each row of a collection."""

    # The name in a condition, e.g. `tag_name`, or `product__category` for a field that's one link further.
    name: str
    element_name: str
    # The model that defines the element.
    model_reference: SemanticModelReference
    # If the element is one link further, the entity of the collection's model that links to it. e.g. `product`.
    link: Optional[EntityReference] = None


@dataclass(frozen=True)
class Collection:
    """The rows of a model that belong to an entity, when there can be many of them. e.g. the tags of an order.

    Joining them would repeat the order, so they can't be used like other fields. A filter can test if there is a row that
    meets a condition, e.g. `EXISTS(order__tags WHERE tag_name = 'gift')`.
    """

    # The name as seen from the entity, e.g. `tags`.
    name: str
    # The model that has the rows, and the foreign entity in it.
    model_reference: SemanticModelReference
    entity_reference: EntityReference
    fields: Tuple[CollectionField, ...]
    # Says why the entity isn't enough to find the rows, if that's the case.
    unsupported_reason: Optional[str]

    @cached_property
    def field_names(self) -> Tuple[str, ...]:  # noqa: D102
        return tuple(dict.fromkeys(field.name for field in self.fields))

    @cached_property
    def clear_field_names(self) -> Tuple[str, ...]:
        """Without the names that more than one linked model has."""
        name_to_count = Counter(field.name for field in self.fields)
        return tuple(name for name, count in name_to_count.items() if count == 1)


class CollectionLookup:
    """Finds the collections of an entity."""

    def __init__(
        self,
        semantic_models: Sequence[SemanticModel],
        semantic_model_lookup: SemanticModelLookup,
        picked_models: Sequence[PickedModel],
    ) -> None:
        """Initializer.

        Args:
            semantic_models: The semantic models in the manifest, so without the ones in `picked_models`.
            semantic_model_lookup: Used to check which semantic models can be joined.
            picked_models: Used to find names that are for one row instead of a collection.
        """
        self._semantic_models = semantic_models
        self._picked_models = picked_models
        self._semantic_model_lookup = semantic_model_lookup
        self._join_evaluator = SemanticModelJoinEvaluator(semantic_model_lookup)

    @cached_property
    def _joined_entity_to_collections(self) -> Mapping[EntityReference, Sequence[Collection]]:
        """The collections by the entity in the other model. e.g. `user` for an entity with the role `buyer`."""
        joined_entity_to_collections: dict[EntityReference, list[Collection]] = defaultdict(list)
        for model in self._semantic_models:
            for entity in model.entities:
                if entity.type is EntityType.FOREIGN:
                    joined_entity_to_collections[EntityReference(entity.name)].append(
                        Collection(
                            name=entity.related_name or model.name,
                            model_reference=model.reference,
                            entity_reference=entity.reference,
                            fields=tuple(self._create_fields(model, entity.reference)),
                            unsupported_reason=self._find_unsupported_reason(model),
                        )
                    )
        return joined_entity_to_collections

    @staticmethod
    def _find_unsupported_reason(model: SemanticModel) -> Optional[str]:
        """With those, the rows to consider depend on a date or a partition, and not only on the entity."""
        if model.has_validity_dimensions:
            return "has rows that are only valid for a period"
        if any(dimension.is_partition for dimension in model.dimensions):
            return "has partitions"
        return None

    def _create_fields(self, model: SemanticModel, entity_reference: EntityReference) -> Iterable[CollectionField]:
        element_references = (
            *(dimension.reference for dimension in model.dimensions),
            *(entity.reference for entity in model.entities),
        )
        for element_reference in element_references:
            if element_reference != entity_reference:
                yield CollectionField(
                    name=element_reference.element_name,
                    element_name=element_reference.element_name,
                    model_reference=model.reference,
                )
        for link in model.entities:
            # A field of the order is the same for all of its tags, so a condition on it belongs outside of the `EXISTS`.
            if link.reference == entity_reference:
                continue
            for linked_model in self._semantic_models:
                if (
                    # With a role, a link to the same model is to another row, e.g. to the manager of an employee.
                    (linked_model.reference != model.reference or link.role is not None)
                    and not linked_model.has_validity_dimensions
                    and self._join_evaluator.is_valid_semantic_model_join(
                        left_semantic_model_reference=model.reference,
                        right_semantic_model_reference=linked_model.reference,
                        on_entity_reference=link.reference,
                    )
                ):
                    for dimension in linked_model.dimensions:
                        yield CollectionField(
                            name=DUNDER.join((link.reference.element_name, dimension.name)),
                            element_name=dimension.name,
                            model_reference=linked_model.reference,
                            link=link.reference,
                        )

    def get_collections(self, entity: AnnotatedSpec) -> Sequence[Collection]:
        """Return the collections of a resolved entity. e.g. for `buyer`, those of `user`."""
        return self.get_collections_in_models(
            tuple(
                SemanticModelElementReference.create_from_references(
                    model_reference, EntityReference(entity.element_name)
                )
                for model_reference in entity.origin_semantic_model_references
            )
        )

    def get_collections_in_models(self, elements: Sequence[SemanticModelElementReference]) -> Sequence[Collection]:
        """Similar to `get_collections` for an entity as defined in the given semantic models."""
        joined_entities: dict[EntityReference, None] = {}
        for element in elements:
            if self._semantic_model_lookup.get_entity_in_semantic_model(element) is not None:
                joined_entities[self._semantic_model_lookup.get_joined_entity_reference(element)] = None
        return tuple(
            itertools.chain.from_iterable(
                self._joined_entity_to_collections.get(joined_entity, ()) for joined_entity in joined_entities
            )
        )

    @cached_property
    def _entity_name_to_joined_entity(self) -> Mapping[str, EntityReference]:
        """The entities by the name in a query. e.g. `user` for `buyer`."""
        return {
            entity.reference.element_name: EntityReference(entity.name)
            for model in self._semantic_models
            for entity in model.entities
        }

    @cached_property
    def _path_to_collections(self) -> Mapping[str, Sequence[Collection]]:
        """The collections by the name in a query, without the entities before the last one. e.g. `order__tags`."""
        path_to_collections: dict[str, list[Collection]] = defaultdict(list)
        for entity_name, joined_entity in self._entity_name_to_joined_entity.items():
            for collection in self._joined_entity_to_collections.get(joined_entity, ()):
                path_to_collections[DUNDER.join((entity_name, collection.name))].append(collection)
        return path_to_collections

    def get_picked_models(self, entity_name: str) -> Sequence[PickedModel]:
        """Return the picked rows that an entity has by its name in a query. e.g. for `buyer`, those of `user`."""
        joined_entity = self._entity_name_to_joined_entity.get(entity_name)
        return tuple(
            picked_model for picked_model in self._picked_models if picked_model.joined_entity == joined_entity
        )

    def get_picked_models_for_field(self, path: str, field_name: str) -> Sequence[PickedModel]:
        """Return the picked rows that are from the collection, e.g. `order__shipments`, and have the field."""
        return tuple(
            picked_model
            for collection in self._path_to_collections[path]
            for picked_model in self._picked_models
            if picked_model.source_model_reference == collection.model_reference
            and picked_model.source_entity_reference == collection.entity_reference
            and field_name in {dimension.name for dimension in picked_model.semantic_model.dimensions}
        )

    def find_picked_row(self, spec_pattern: SpecPattern) -> Optional[Tuple[str, PickedModel]]:
        """Find the name of a picked row that was used like a field, e.g. `order__latest_shipment`.

        Returns the name and the semantic model with its fields.
        """
        for entity_name in self._entity_name_to_joined_entity:
            for picked_model in self.get_picked_models(entity_name):
                element_name = picked_model.pick_reference.element_name
                entity_links = (EntityReference(entity_name),)
                if spec_pattern.match(
                    (DimensionSpec(element_name, entity_links), EntitySpec(element_name, entity_links))
                ):
                    return DUNDER.join((entity_name, element_name)), picked_model
        return None

    def has_path(self, path: str) -> bool:
        """Whether this is the name of a collection in a query, e.g. `order__tags`."""
        return path in self._path_to_collections

    def is_date(self, field: CollectionField) -> bool:
        """Whether the field is a time dimension."""
        model = self._semantic_model_lookup.get_by_reference(field.model_reference)
        return model is not None and any(
            dimension.name == field.element_name and dimension.type is DimensionType.TIME
            for dimension in model.dimensions
        )

    @staticmethod
    def has_one_row(collection: Collection, entity: AnnotatedSpec) -> bool:
        """Whether a metric that has the entity already has one row of the collection for each of its rows.

        e.g. a metric that counts tags gets to `order` through the entity that makes the tags a collection of the order.
        The entity matters for a model that links to itself. An employee is one of the reports of the `manager`, and has
        many reports as an `employee`.
        """
        return (
            collection.model_reference in entity.origin_semantic_model_references
            and collection.entity_reference.element_name == entity.element_name
        )

    def get_each_field_names(self, collection: Collection) -> Sequence[str]:
        """The fields that can be used in `EACH(...)`."""
        date_names = {field.name for field in collection.fields if self.is_date(field)}
        return tuple(name for name in collection.clear_field_names if name not in date_names)

    def get_group_by_name(self, collection: Collection, field: CollectionField) -> str:
        """The normal name of a field, for metrics that have one row of the collection for each of their rows.

        e.g. `tag__tag_name` for the field `tag_name` of `order__tags`.
        """
        model = self._semantic_model_lookup.get_by_reference(collection.model_reference)
        assert model is not None
        primary_entity_name = SemanticModelHelper.resolved_primary_entity(model).element_name
        if field.link is not None or field.name == primary_entity_name:
            return field.name
        return DUNDER.join((primary_entity_name, field.name))

    def find_field(self, spec_pattern: SpecPattern) -> Optional[Tuple[str, CollectionField]]:
        """Find a field that was used like a normal one, e.g. `order__tag_name` or `order__tags__tag_name`.

        Returns the field and the name of the collection, e.g. `order__tags`.
        """
        for spec, match in self._spec_to_field.items():
            if spec_pattern.match((spec,)):
                return match
        return None

    @cached_property
    def _spec_to_field(self) -> Mapping[InstanceSpec, Tuple[str, CollectionField]]:
        spec_to_field: dict[InstanceSpec, Tuple[str, CollectionField]] = {}
        for path, collections in self._path_to_collections.items():
            path_elements = tuple(EntityReference(element_name) for element_name in path.split(DUNDER))
            for field in itertools.chain.from_iterable(collection.fields for collection in collections):
                if field.link is not None:
                    continue
                for entity_links in (path_elements[:-1], path_elements):
                    for spec in (
                        DimensionSpec(element_name=field.element_name, entity_links=entity_links),
                        *(
                            TimeDimensionSpec(
                                element_name=field.element_name,
                                entity_links=entity_links,
                                time_granularity=ExpandedTimeGranularity.from_time_granularity(grain),
                            )
                            for grain in TimeGranularity
                        ),
                        *(
                            TimeDimensionSpec(
                                element_name=field.element_name, entity_links=entity_links, date_part=date_part
                            )
                            for date_part in DatePart
                        ),
                    ):
                        spec_to_field.setdefault(spec, (path, field))
        return spec_to_field
