from __future__ import annotations

import itertools
import logging
from collections import defaultdict
from collections.abc import Iterable, Set
from typing import Tuple

from ehat_semantics.model.linkable_element_property import GroupByItemProperty
from ehat_semantics.model.semantics.linkable_element import LinkableElementType
from ehat_semantics.model.semantics.linkable_element_set_base import AnnotatedSpec
from ehat_semantics.model.semantics.semantic_model_join_evaluator import SemanticModelJoinEvaluator
from ehat_semantics.model.semantics.semantic_model_lookup import SemanticModelLookup
from ehat_semantics.semantic_graph.attribute_resolution.group_by_item_set import GroupByItemSet
from ehat_semantics.semantic_graph.lookups.manifest_object_lookup import ManifestObjectLookup
from ehat_semantics.semantic_graph.model_id import SemanticModelId
from ehat_semantics.time.granularity import ExpandedTimeGranularity

from ehat_semantic_interfaces.enum_extension import assert_values_exhausted
from ehat_semantic_interfaces.protocols import Dimension, SemanticModel
from ehat_semantic_interfaces.references import EntityReference, SemanticModelElementReference
from ehat_semantic_interfaces.type_enums import DatePart, DimensionType, EntityType, TimeGranularity

logger = logging.getLogger(__name__)


class FilterOnlyItemResolver:
    """Finds the dimensions of child models, which can be used to filter a base model but not to group it.

    A child model can be joined to the base model with an entity, but not the other way around. e.g. `order_tags` is a
    child of `orders` through `order`, which is foreign in `order_tags` and primary in `orders`. Joining the tags to the
    orders would repeat an order for each of its tags, so `order__tag_name` is only valid in a filter, which tests if
    there is a matching tag.
    """

    def __init__(  # noqa: D107
        self, manifest_object_lookup: ManifestObjectLookup, semantic_model_lookup: SemanticModelLookup
    ) -> None:
        self._manifest_object_lookup = manifest_object_lookup
        self._semantic_model_lookup = semantic_model_lookup
        self._join_evaluator = SemanticModelJoinEvaluator(semantic_model_lookup)

    def resolve(self, base_model_id: SemanticModelId, reachable_names: Set[Tuple[str, ...]]) -> GroupByItemSet:
        """Return the filter-only items for the base model.

        Args:
            base_model_id: The model that has the rows to filter.
            reachable_names: Names of the elements that can be reached with joins, without the time grain. e.g.
                `("order", "status")`. Those always take precedence, at any grain.
        """
        base_model = self._manifest_object_lookup.model_id_to_lookup[base_model_id].semantic_model
        items: list[AnnotatedSpec] = []
        ambiguous_items: list[AnnotatedSpec] = []

        for entity in base_model.entities:
            # The entity has to identify a row of the base model. e.g. for `accounts` with a `parent_account` that is another
            # account, notes on the parent account aren't about this one.
            if entity.type is not EntityType.PRIMARY and entity.type is not EntityType.UNIQUE:
                continue
            dimension_name_to_sources: dict[str, list[Tuple[SemanticModel, Dimension]]] = defaultdict(list)
            for lookup in self._manifest_object_lookup.entity_name_to_model_lookups[entity.name]:
                if self._is_child(lookup.semantic_model, base_model, entity.reference):
                    for dimension in lookup.semantic_model.dimensions:
                        dimension_name_to_sources[dimension.name].append((lookup.semantic_model, dimension))

            for dimension_name, sources in dimension_name_to_sources.items():
                if (entity.name, dimension_name) in reachable_names:
                    continue
                if len(sources) > 1:
                    for child_model, dimension in sources:
                        ambiguous_items.extend(self._create_items(base_model, entity.reference, child_model, dimension))
                    continue
                ((child_model, dimension),) = sources
                if self._can_match_rows(base_model, child_model):
                    items.extend(self._create_items(base_model, entity.reference, child_model, dimension))

        return GroupByItemSet(annotated_specs=tuple(items), ambiguous_specs=tuple(ambiguous_items))

    def _is_child(self, model: SemanticModel, base_model: SemanticModel, entity: EntityReference) -> bool:
        # The filter compares the entity of this name in both models. If it's the role of an entity in the child, it joins to
        # another entity of the base model. e.g. an `order` that is the role of a `purchase` isn't the `order` in `orders`.
        joined_entity = self._semantic_model_lookup.get_joined_entity_reference(
            SemanticModelElementReference.create_from_references(model.reference, entity)
        )
        if joined_entity != entity:
            return False
        return self._join_evaluator.is_valid_semantic_model_join(
            left_semantic_model_reference=model.reference,
            right_semantic_model_reference=base_model.reference,
            on_entity_reference=entity,
        ) and not self._join_evaluator.is_valid_semantic_model_join(
            left_semantic_model_reference=base_model.reference,
            right_semantic_model_reference=model.reference,
            on_entity_reference=entity,
        )

    @staticmethod
    def _can_match_rows(base_model: SemanticModel, child_model: SemanticModel) -> bool:
        """Whether the entity is enough to match the rows of the models.

        With a validity window, a row is only valid for some dates. With a common partition dimension, only rows
        in the same partition belong together.
        """
        base_partitions = {dimension.name for dimension in base_model.dimensions if dimension.is_partition}
        return (
            not base_model.has_validity_dimensions
            and not child_model.has_validity_dimensions
            and not any(
                dimension.is_partition and dimension.name in base_partitions for dimension in child_model.dimensions
            )
        )

    @staticmethod
    def _create_items(
        base_model: SemanticModel, entity: EntityReference, child_model: SemanticModel, dimension: Dimension
    ) -> Iterable[AnnotatedSpec]:
        """Create the items for a dimension, with one for each standard grain and date part of a time dimension."""

        def create(
            element_type: LinkableElementType,
            grain: TimeGranularity | None = None,
            date_part: DatePart | None = None,
        ) -> AnnotatedSpec:
            return AnnotatedSpec.create(
                element_type=element_type,
                element_name=dimension.name,
                properties=(GroupByItemProperty.FILTER_ONLY,)
                + ((GroupByItemProperty.DATE_PART,) if date_part is not None else ()),
                origin_model_ids=(SemanticModelId.get_instance(child_model.name),),
                derived_from_semantic_models=(base_model.reference, child_model.reference),
                entity_links=(entity,),
                metric_subquery_entity_links=None,
                time_grain=ExpandedTimeGranularity.from_time_granularity(grain) if grain is not None else None,
                date_part=date_part,
            )

        if dimension.type is DimensionType.CATEGORICAL:
            return (create(LinkableElementType.DIMENSION),)
        elif dimension.type is DimensionType.TIME:
            assert dimension.type_params is not None, "Validation checks that a time dimension has `type_params`"
            min_grain = dimension.type_params.time_granularity
            return itertools.chain(
                (
                    create(LinkableElementType.TIME_DIMENSION, grain=grain)
                    for grain in TimeGranularity
                    if grain.to_int() >= min_grain.to_int()
                ),
                (
                    create(LinkableElementType.TIME_DIMENSION, date_part=date_part)
                    for date_part in DatePart
                    if min_grain in date_part.compatible_granularities
                ),
            )
        else:
            assert_values_exhausted(dimension.type)
