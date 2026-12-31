from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from typing import Iterable, Optional, Tuple

from ehat_semantics.model.linkable_element_property import GroupByItemProperty
from ehat_semantics.model.semantics.linkable_element_set_base import AnnotatedSpec
from ehat_semantics.semantic_graph.attribute_resolution.group_by_item_set import (
    GroupByItemSet,
)
from ehat_semantics.specs.entity_spec import EntitySpec
from ehat_semantics.specs.instance_spec import LinkableInstanceSpec
from ehat_semantics.specs.linkable_spec_set import LinkableSpecSet
from ehat_semantics.specs.spec_set import InstanceSpecSet
from ehat_semantics.sql.sql_bind_parameters import SqlBindParameterSet

from ehat_semantic_interfaces.dataclass_serialization import SerializableDataclass
from ehat_semantic_interfaces.references import EntityReference, SemanticModelReference


@dataclass(frozen=True)
class ChildRowMatch:
    """Describes how to find the rows of a child model that belong to a row. e.g. the tags of an order."""

    # The model with the foreign entity.
    model_reference: SemanticModelReference
    # The entity that is in both models.
    entity_reference: EntityReference

    @staticmethod
    def create_from_annotated_spec(annotated_spec: AnnotatedSpec) -> ChildRowMatch:
        """Create this from an item with `GroupByItemProperty.FILTER_ONLY`, e.g. `order__tag_name`."""
        (model_reference,) = annotated_spec.origin_semantic_model_references
        (entity_name,) = annotated_spec.entity_link_names
        return ChildRowMatch(model_reference=model_reference, entity_reference=EntityReference(entity_name))

    @staticmethod
    def find_in_annotated_specs(annotated_specs: Iterable[AnnotatedSpec]) -> Optional[ChildRowMatch]:
        """Return the match for the items of a filter, or `None` if they aren't from a child model.

        Query resolution checks that all items are from the same model if one is from a child model.
        """
        for annotated_spec in annotated_specs:
            if GroupByItemProperty.FILTER_ONLY in annotated_spec.property_set:
                return ChildRowMatch.create_from_annotated_spec(annotated_spec)
        return None


@dataclass(frozen=True)
class WhereFilterSpec(SerializableDataclass):
    """Similar to the WhereFilter, but with the where_sql_template rendered and used elements extracted.

    For example:

    WhereFilter(where_sql_template="{{ Dimension('listing__country') }} == 'US'"))

    ->

    WhereFilterSpec(
        where_sql="listing__country == 'US'",
        bind_parameter_set: SqlBindParameters(),
        linkable_specs: (
            DimensionSpec(
                element_name='country',
                entity_links=('listing',),
        ),
        linkable_elements: (
            LinkableDimension(
                semantic_model_origin=SemanticModelReference(semantic_model_name='listings_latest')
                element_name='country',
                ...
            )
        )
    )
    """

    # Debating whether where_sql / bind_parameter_set belongs here. where_sql may become dialect specific if we introduce
    # quoted identifiers later.
    where_sql: str
    bind_parameters: SqlBindParameterSet
    element_set: GroupByItemSet

    @cached_property
    def child_match(self) -> Optional[ChildRowMatch]:
        """If set, this keeps the rows that have a row in a child model for which `where_sql` is true.

        All items in `element_set` are from that model. See `FilterOnlyItemResolver`.
        """
        return ChildRowMatch.find_in_annotated_specs(self.element_set.annotated_specs)

    @cached_property
    def linkable_spec_set(self) -> LinkableSpecSet:
        """Return the `LinkableSpecSet` of the group-by items needed to apply this filter."""
        return LinkableSpecSet.create_from_specs(self.linkable_specs)

    @cached_property
    def linkable_specs(self) -> Tuple[LinkableInstanceSpec, ...]:
        """The group-by items needed to apply this filter.

        For a child match, that's the entity that identifies a row. The result of the filter only depends on the entity, so
        it's planned like a filter such as `{{ Entity('order') }} = 1`.
        """
        if self.child_match is not None:
            return (EntitySpec.create_from_reference(self.child_match.entity_reference),)
        return self.element_set.specs

    @cached_property
    def instance_spec_set(self) -> InstanceSpecSet:  # noqa: D102
        return InstanceSpecSet.create_from_specs(self.linkable_specs)
