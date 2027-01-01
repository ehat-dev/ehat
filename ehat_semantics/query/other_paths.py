from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Dict, Iterable, Optional, Sequence, Tuple

from ehat_semantics.model.linkable_element_property import GroupByItemProperty
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from ehat_semantics.model.semantics.element_filter import GroupByItemSetFilter
from ehat_semantics.specs.patterns.spec_pattern import SpecPattern
from ehat_semantics.specs.patterns.typed_patterns import EntityPattern
from ehat_semantics.specs.spec_set import group_specs_by_type
from ehat_semantics.toolkit.collections.ordered_set import MutableOrderedSet

from ehat_semantic_interfaces.call_parameter_sets import EntityCallParameterSet, MetricCallParameterSet
from ehat_semantic_interfaces.naming.keywords import DUNDER
from ehat_semantic_interfaces.protocols.metric import Metric
from ehat_semantic_interfaces.references import EntityReference, MetricReference

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OtherPaths:
    """The other join paths for a name in a query, so that it's visible that there was a choice.

    e.g. for events, `customer__country` is `order__customer__country`, and it could be `subscription__customer__country` as
    well. Names don't have the time grain.
    """

    # The name in the query.
    name: str
    # The metrics that use the name for this path. A metric is in multiple items if its inputs use different paths.
    metric_names: Tuple[str, ...]
    # The full name for the path that was used.
    full_name: str
    # The full names for the other paths of these metrics.
    other_full_names: Tuple[str, ...]


def create_entity_pattern(metric_call: MetricCallParameterSet) -> Optional[EntityPattern]:
    """Return the pattern for the entity in `group_by`, which is a name for the metric in the call.

    e.g. `Metric('event_total', group_by=['order__customer'])`. Returns None if there isn't exactly one.
    """
    if len(metric_call.group_by) != 1:
        return None
    entity_names = metric_call.group_by[0].element_name.split(DUNDER)
    return EntityPattern.from_call_parameter_set(
        EntityCallParameterSet(
            entity_path=tuple(EntityReference(name) for name in entity_names[:-1]),
            entity_reference=EntityReference(entity_names[-1]),
        )
    )


def is_same_key_in_query(
    manifest_lookup: SemanticManifestLookup,
    queried_metric_references: Sequence[MetricReference],
    full_name: Tuple[str, ...],
    entity_name: str,
) -> bool:
    """Return whether the queried metrics can be joined with a metric by the entity, if that metric uses the full name for it.

    They're joined by the last entity. That can be a role, such as `buyer` for `customer`. Then `customer` has to be the
    `buyer` for the queried metrics as well. Otherwise, it's another customer, or a name that isn't clear.
    """
    metric_lookup = manifest_lookup.metric_lookup
    return full_name[-1] == entity_name or {
        queried_full_name
        for metric_reference in queried_metric_references
        for queried_full_name in metric_lookup.find_full_names(metric_reference, (entity_name,)).values()
    } == {full_name[-1:]}


class OtherPathFinder:
    """Collects the other join paths for the names in a valid query."""

    def __init__(self, manifest_lookup: SemanticManifestLookup) -> None:  # noqa: D107
        self._manifest_lookup = manifest_lookup
        self._metric_lookup = manifest_lookup.metric_lookup
        self._entity_name_to_roles = manifest_lookup.semantic_model_lookup.entity_name_to_roles
        # The name, its full name and the other full names -> the metrics.
        self._paths_to_metric_names: Dict[Tuple[str, str, Tuple[str, ...]], MutableOrderedSet[str]] = {}

    def add_names(self, metric_references: Sequence[MetricReference], name_patterns: Iterable[SpecPattern]) -> None:
        """Add names that are used for all the given metrics. Without metrics, a name isn't a join path from somewhere."""
        for name_pattern in name_patterns:
            if not name_pattern.name_elements:
                continue
            for metric_reference in metric_references:
                for simple_metric in self._metric_lookup.get_simple_metrics(metric_reference):
                    full_name, other_names = self._find_names(simple_metric, name_pattern)
                    self._add(name_pattern, metric_reference, full_name, other_names)

    def _find_names(
        self, simple_metric: Metric, name_pattern: SpecPattern
    ) -> Tuple[Optional[Tuple[str, ...]], Sequence[Tuple[str, ...]]]:
        """Return the full name for the name in the pattern, and the full names of the other join paths."""
        specs = self._metric_lookup.get_common_group_by_items(
            metric_references=(MetricReference(simple_metric.name),)
        ).specs
        full_name = self._metric_lookup.find_full_name(simple_metric, name_pattern.name_elements, specs)
        possible_names = {
            tuple(entity_link.element_name for entity_link in spec.entity_links) + (spec.element_name,)
            for spec in group_specs_by_type(
                name_pattern.match_any_meaning(specs, self._entity_name_to_roles)
            ).linkable_specs
        }
        return full_name, tuple(
            name
            for name in sorted(possible_names)
            if name != full_name and self._metric_lookup.is_join_path(simple_metric, name)
        )

    def _add(
        self,
        name_pattern: SpecPattern,
        metric_reference: MetricReference,
        full_name: Optional[Tuple[str, ...]],
        other_names: Sequence[Tuple[str, ...]],
    ) -> None:
        if full_name is not None and other_names:
            paths = (
                DUNDER.join(name_pattern.name_elements),
                DUNDER.join(full_name),
                tuple(DUNDER.join(other_name) for other_name in other_names),
            )
            self._paths_to_metric_names.setdefault(paths, MutableOrderedSet()).add(metric_reference.element_name)

    def add_metric_call(
        self, queried_metric_references: Sequence[MetricReference], metric_call: MetricCallParameterSet
    ) -> None:
        """Add the name in the `group_by` of a metric, which is in a filter or a group-by item for the queried metrics."""
        entity_pattern = create_entity_pattern(metric_call)
        if entity_pattern is None:
            return
        metric_reference = metric_call.metric_reference
        full_name, other_names = self._find_names(
            simple_metric=self._metric_lookup.get_simple_metrics(metric_reference)[0],
            name_pattern=entity_pattern,
        )
        set_filter = GroupByItemSetFilter.create(any_properties_allowlist=(GroupByItemProperty.METRIC,))
        # The queried metrics need the last entity as well, as that's what the results are joined by.
        available_items = (
            self._metric_lookup.get_common_group_by_items(queried_metric_references, set_filter)
            if queried_metric_references
            else self._metric_lookup.get_group_by_items_for_distinct_values_query(set_filter)
        )
        available_names = {
            tuple(entity_link.element_name for entity_link in spec.metric_subquery_entity_links)
            for spec in group_specs_by_type(available_items.specs).group_by_metric_specs
            if spec.element_name == metric_reference.element_name
            and spec.entity_links == spec.metric_subquery_entity_links[-1:]
        }
        self._add(
            entity_pattern,
            metric_reference,
            full_name,
            tuple(name for name in other_names if name in available_names),
        )

    @property
    def other_paths(self) -> Tuple[OtherPaths, ...]:  # noqa: D102
        return tuple(
            OtherPaths(
                name=name, metric_names=tuple(metric_names), full_name=full_name, other_full_names=other_full_names
            )
            for (name, full_name, other_full_names), metric_names in self._paths_to_metric_names.items()
        )
