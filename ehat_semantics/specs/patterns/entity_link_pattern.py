from __future__ import annotations

import dataclasses
import logging
from dataclasses import dataclass
from enum import Enum
from typing import Any, FrozenSet, Iterable, List, Mapping, Optional, Sequence, Tuple

from ehat_semantics.model.linkable_element_property import GroupByItemProperty
from ehat_semantics.model.semantics.element_filter import GroupByItemSetFilter
from ehat_semantics.specs.instance_spec import InstanceSpec, LinkableInstanceSpec
from ehat_semantics.specs.patterns.full_name import FullNamePattern
from ehat_semantics.specs.patterns.spec_pattern import SpecPattern
from ehat_semantics.specs.spec_set import group_specs_by_type
from more_itertools import is_sorted
from typing_extensions import override

from ehat_semantic_interfaces.references import EntityReference
from ehat_semantic_interfaces.type_enums.date_part import DatePart

logger = logging.getLogger(__name__)


class ParameterSetField(Enum):
    """The fields of the SpecPatternParameterSet class used for matching in the EntityLinkPattern.

    Considering moving this to be a part of the specs module / classes.
    """

    ELEMENT_NAME = "element_name"
    ENTITY_LINKS = "entity_links"
    TIME_GRANULARITY = "time_granularity_name"
    DATE_PART = "date_part"
    METRIC_SUBQUERY_ENTITY_LINKS = "metric_subquery_entity_links"

    def __lt__(self, other: Any) -> bool:  # type: ignore[misc]
        """Allow for ordering so that a sequence of these can be consistently represented for test snapshots."""
        if self.__class__ is other.__class__:
            return self.value < other.value
        return NotImplemented


@dataclass(frozen=True)
class SpecPatternParameterSet:
    """See EntityPathPattern for more details."""

    # Specify the field values to compare. None can't be used to signal "don't compare" because sometimes a pattern
    # needs to match a spec where the field is None. These should be sorted.
    fields_to_compare: Tuple[ParameterSetField, ...]

    # The name of the element in the semantic model
    element_name: Optional[str] = None
    # The entities used for joining semantic models.
    entity_links: Optional[Tuple[EntityReference, ...]] = None
    # Properties of time dimensions to match.
    time_granularity_name: Optional[str] = None
    date_part: Optional[DatePart] = None
    metric_subquery_entity_links: Optional[Tuple[EntityReference, ...]] = None
    descending: Optional[bool] = None

    @staticmethod
    def from_parameters(  # noqa: D102
        fields_to_compare: Sequence[ParameterSetField],
        element_name: Optional[str] = None,
        entity_links: Optional[Sequence[EntityReference]] = None,
        time_granularity_name: Optional[str] = None,
        date_part: Optional[DatePart] = None,
        metric_subquery_entity_links: Optional[Tuple[EntityReference, ...]] = None,
        descending: Optional[bool] = None,
    ) -> SpecPatternParameterSet:
        return SpecPatternParameterSet(
            fields_to_compare=tuple(sorted(fields_to_compare)),
            element_name=element_name,
            entity_links=tuple(entity_links) if entity_links is not None else None,
            time_granularity_name=time_granularity_name,
            date_part=date_part,
            metric_subquery_entity_links=metric_subquery_entity_links,
            descending=descending,
        )

    def __post_init__(self) -> None:
        """Check that fields_to_compare is sorted so that patterns that do the same thing can be compared."""
        assert is_sorted(self.fields_to_compare), "`fields_to_compare` must be sorted."


@dataclass(frozen=True)
class EntityLinkPattern(SpecPattern):
    """A pattern that matches group-by-items using the entity-link-path specification.

    The entity link path specifies how a group-by-item for a metric query should be constructed. The group-by-item
    is obtained by joining the semantic model containing the measure to a semantic model containing the group-by-
    item using a specified entity. Additional semantic models can be joined using additional entities to obtain the
    group-by-item. The series of entities that are used form the entity path. Since the entity path does not specify
    which semantic models need to be used, additional resolution is done in later stages to generate the necessary SQL.

    The entity links that are specified is used as a suffix match.
    """

    parameter_set: SpecPatternParameterSet

    def _match_entity_links(self, candidate_specs: Sequence[LinkableInstanceSpec]) -> Sequence[LinkableInstanceSpec]:
        assert self.parameter_set.entity_links is not None
        num_links_to_check = len(self.parameter_set.entity_links)
        matching_specs: Sequence[LinkableInstanceSpec] = tuple(
            candidate_spec
            for candidate_spec in candidate_specs
            if (
                self.parameter_set.entity_links[-num_links_to_check:]
                == candidate_spec.entity_links[-num_links_to_check:]
            )
        )

        # e.g. `listing__country` is also the end of `booking__listing__country`. A name that is used as it is isn't short for
        # another one. Without that, all of them are returned, as it isn't clear which one is meant.
        return tuple(spec for spec in matching_specs if len(spec.entity_links) == num_links_to_check) or matching_specs

    def _match_time_granularities(
        self, candidate_specs: Sequence[LinkableInstanceSpec]
    ) -> Sequence[LinkableInstanceSpec]:
        """Do a partial match on time granularities."""
        matching_specs: Sequence[LinkableInstanceSpec] = tuple(
            candidate_spec
            for candidate_spec in group_specs_by_type(candidate_specs).time_dimension_specs
            if candidate_spec.time_granularity_name
            == (self.parameter_set.time_granularity_name.lower() if self.parameter_set.time_granularity_name else None)
        )

        return matching_specs

    @override
    def match(self, candidate_specs: Iterable[InstanceSpec]) -> Sequence[LinkableInstanceSpec]:
        filtered_candidate_specs = group_specs_by_type(candidate_specs).linkable_specs
        # Time granularity is handled separately because it's comparing a string input to an ExpandedTimeGranularity.
        if ParameterSetField.TIME_GRANULARITY in self.parameter_set.fields_to_compare:
            filtered_candidate_specs = self._match_time_granularities(filtered_candidate_specs)

        other_keys_to_check = set(
            field_to_compare.value for field_to_compare in self.parameter_set.fields_to_compare
        ).difference({ParameterSetField.ENTITY_LINKS.value, ParameterSetField.TIME_GRANULARITY.value})

        matching_specs: List[LinkableInstanceSpec] = []
        parameter_set_values = tuple(getattr(self.parameter_set, key_to_check) for key_to_check in other_keys_to_check)
        for spec in filtered_candidate_specs:
            spec_values = tuple(getattr(spec, key_to_check, None) for key_to_check in other_keys_to_check)
            if spec_values == parameter_set_values:
                matching_specs.append(spec)

        # Entity links could be a partial match, so it's handled separately. This is the last step, as an item for another
        # element doesn't say which entity links are meant.
        if ParameterSetField.ENTITY_LINKS in self.parameter_set.fields_to_compare:
            return self._match_entity_links(matching_specs)
        return matching_specs

    @property
    @override
    def name_elements(self) -> Tuple[str, ...]:
        element_name = self.parameter_set.element_name
        entity_links = self.parameter_set.entity_links
        if element_name is None or entity_links is None:
            return ()
        return tuple(entity_link.element_name for entity_link in entity_links) + (element_name,)

    @override
    def with_name_elements(self, name_elements: Tuple[str, ...]) -> EntityLinkPattern:
        return dataclasses.replace(
            self,
            parameter_set=dataclasses.replace(
                self.parameter_set,
                entity_links=tuple(EntityReference(name) for name in name_elements[:-1]),
                element_name=name_elements[-1],
            ),
        )

    @override
    def match_any_meaning(
        self, candidate_specs: Iterable[InstanceSpec], entity_name_to_roles: Mapping[str, Sequence[str]]
    ) -> Sequence[InstanceSpec]:
        spec_set = group_specs_by_type(candidate_specs)
        # A dimension always needs an entity in the name.
        specs = spec_set.linkable_specs if self.parameter_set.entity_links else spec_set.entity_specs
        full_names = {
            tuple(entity_link.element_name for entity_link in spec.entity_links) + (spec.element_name,)
            for spec in specs
        }
        return tuple(
            spec
            for full_name in sorted(full_names)
            if self._could_mean(self.name_elements, full_name, entity_name_to_roles)
            for spec in self.with_name_elements(full_name).match(FullNamePattern(full_name).match(specs))
        )

    @staticmethod
    def _could_mean(
        name: Tuple[str, ...], full_name: Tuple[str, ...], entity_name_to_roles: Mapping[str, Sequence[str]]
    ) -> bool:
        """Return whether the name is the end of the full name, if each entity can also have one of its roles.

        e.g. `customer__country` could mean `order__customer__country` and `sale__buyer__country`.
        """
        return 0 < len(name) <= len(full_name) and all(
            full_name_element == name_element or full_name_element in entity_name_to_roles.get(name_element, ())
            for name_element, full_name_element in zip(name, full_name[-len(name) :])
        )

    @property
    @override
    def element_pre_filter(self) -> GroupByItemSetFilter:
        element_names: Optional[FrozenSet[str]] = None
        if ParameterSetField.ELEMENT_NAME in self.parameter_set.fields_to_compare:
            element_names = frozenset({self.parameter_set.element_name}) if self.parameter_set.element_name else None
        if (
            self.parameter_set.metric_subquery_entity_links is None
            or len(self.parameter_set.metric_subquery_entity_links) == 0
        ):
            return GroupByItemSetFilter.create(
                element_name_allowlist=element_names, any_properties_denylist=(GroupByItemProperty.METRIC,)
            )

        return GroupByItemSetFilter.create(
            element_name_allowlist=element_names,
        )
