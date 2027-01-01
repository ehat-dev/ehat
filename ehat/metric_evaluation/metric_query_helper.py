from __future__ import annotations

import itertools
import logging
from collections.abc import Iterable
from dataclasses import replace
from typing import Optional

from ehat_semantics.model.semantics.metric_lookup import MetricLookup
from ehat_semantics.specs.instance_spec import LinkableInstanceSpec
from ehat_semantics.specs.linkable_spec_set import LinkableSpecSet
from ehat_semantics.specs.metric_spec import MetricSpec
from ehat_semantics.specs.simple_metric_input_spec import JoinToTimeSpineDescription
from ehat_semantics.specs.time_dimension_spec import TimeDimensionSpec
from ehat_semantics.specs.where_filter.where_filter_spec import WhereFilterSpec
from ehat_semantics.toolkit.collections.ordered_set import MutableOrderedSet, OrderedSet
from ehat_semantics.toolkit.dataclass_helpers import fast_frozen_dataclass
from ehat_semantics.toolkit.ehat_type_aliases import AnyLengthTuple

from ehat.metric_evaluation.plan.query_element import MetricQueryElement, MetricQueryPropertySet
from ehat.plan_conversion.node_processor import PredicatePushdownState
from ehat_semantic_interfaces.references import MetricReference
from ehat_semantic_interfaces.type_enums import MetricType, TimeGranularity

logger = logging.getLogger(__name__)


@fast_frozen_dataclass()
class OffsetInputAlignment:
    """How to line up unaggregated inputs with their output calendar."""

    # Use the source's base grain if no bucket anchor can represent the shift.
    join_grain: Optional[TimeGranularity] = None
    # Shifted dates needed only during filtering.
    filter_time_specs: tuple[TimeDimensionSpec, ...] = ()
    # When choosing period starts, first select the distinct eligible output periods.
    period_start: Optional[TimeDimensionSpec] = None
    # For a filtered calendar group, map each fact once across unequal month lengths.
    shift_fact_date: bool = False


class MetricQueryHelper:
    """Helper methods for metric queries.

    This is a WIP as additional consolidation / restructuring is needed.
    """

    def __init__(self, metric_lookup: MetricLookup) -> None:  # noqa: D107
        self._metric_lookup = metric_lookup

    @staticmethod
    def offset_join_grain(
        time_specs: Iterable[TimeDimensionSpec],
        offset_grains: Iterable[TimeGranularity],
        time_filters: Iterable[WhereFilterSpec] = (),
    ) -> Optional[TimeGranularity]:
        """Return a requested anchor only if whole output buckets can be shifted together.

        A month may split a week, and subtracting a month from a Monday need not give a
        Monday. For incompatible buckets use the fact's base grain before aggregation.
        """
        specs = tuple(time_specs)
        grains = {spec.base_granularity for spec in specs if spec.base_granularity}
        if not grains:
            return None
        anchor = min(grains)
        grains.update(offset_grains)
        filtered_specs = tuple(
            spec for predicate in time_filters for spec in predicate.linkable_spec_set.time_dimension_specs
        )
        grains.update(spec.base_granularity for spec in filtered_specs if spec.base_granularity)
        # A weekday can vary within a month. A week can even span two calendar years.
        if any(
            spec.date_part and (anchor is TimeGranularity.WEEK or anchor not in spec.date_part.compatible_granularities)
            for spec in (*specs, *filtered_specs)
        ):
            return None
        if min(grains) < anchor or (anchor is TimeGranularity.WEEK and anchor < max(grains)):
            return None
        return anchor

    @classmethod
    def offset_input_alignment(
        cls,
        queried_specs: tuple[TimeDimensionSpec, ...],
        required_specs: tuple[TimeDimensionSpec, ...],
        first_join: Optional[JoinToTimeSpineDescription],
        input_offsets: tuple[MetricSpec, ...],
    ) -> OffsetInputAlignment:
        """Choose a common anchor and preserve filter operands separately from grouping keys."""
        shifts = tuple(shift for shift in (first_join, *input_offsets) if shift)
        if not shifts:
            return OffsetInputAlignment()

        grains = []
        for shift in shifts:
            if shift.standard_offset_window:
                grains.append(TimeGranularity(shift.standard_offset_window.granularity))
            elif shift.offset_to_grain:
                grains.append(shift.offset_to_grain)
        if not grains:
            return OffsetInputAlignment()

        if first_join is None:
            # A source-only predicate (e.g. archive hour) has already run before
            # the first offset. A later daily calendar cannot reproduce its hour.
            output_dates = {
                spec
                for offset in input_offsets
                for predicate in offset.where_filter_specs
                for spec in predicate.linkable_spec_set.time_dimension_specs
            }
            required_specs = tuple(spec for spec in required_specs if spec in output_dates)
        hidden = tuple(spec for spec in required_specs if spec not in queried_specs and not spec.has_custom_grain)
        # Months have unequal lengths. In a total for a week or longer, shift each fact forward once. Looking
        # back from March 28-31 would count February 28 four times. Daily output still shows one lookup per day.
        shift_fact_date = any(grain > TimeGranularity.WEEK for grain in grains) and all(
            TimeGranularity.MONTH in spec.date_part.compatible_granularities
            if spec.date_part
            else spec.has_custom_grain
            or (spec.base_granularity is not None and spec.base_granularity > TimeGranularity.DAY)
            for spec in queried_specs
        )
        if any(spec.has_custom_grain for spec in queried_specs):
            # Use the physical anchor, but still replace hidden months and years with output dates.
            if not all(shift.standard_offset_window for shift in shifts):
                return OffsetInputAlignment(filter_time_specs=hidden)
            return OffsetInputAlignment(
                # The day is enough to find the custom period of an hourly fact.
                join_grain=cls.offset_join_grain((*queried_specs, *hidden), grains),
                filter_time_specs=hidden,
                shift_fact_date=shift_fact_date,
            )
        # Hidden dates can narrow a compatible period, but cannot make a
        # month shift line up with a visible week or year.
        join_grain = cls.offset_join_grain(queried_specs, grains)
        if join_grain is TimeGranularity.WEEK and any(shift.offset_to_grain for shift in shifts):
            # The start of a week is one day. Whole weeks of facts would count the other six days too.
            join_grain = None
        period_start = None
        if any(shift.offset_to_grain for shift in shifts):
            if hidden or input_offsets:
                # Period predicates reference the custom key itself, not its implicit base day.
                hidden = tuple(spec for spec in required_specs if spec not in queried_specs)
                # A Tuesday filter selects the week, but the period starts on Monday.
                timestamps = tuple(spec for spec in queried_specs if spec.base_granularity)
                if timestamps:
                    period_start = min(timestamps, key=lambda spec: spec.base_granularity_sort_key)
        elif hidden and join_grain is not None:
            join_grain = cls.offset_join_grain((*queried_specs, *hidden), grains)
        return OffsetInputAlignment(
            join_grain=join_grain,
            filter_time_specs=hidden,
            period_start=period_start,
            shift_fact_date=shift_fact_date,
        )

    def _has_conversion_input(self, reference: MetricReference) -> bool:
        """Check for attribution below a derived expression, visiting shared inputs once."""
        pending = [reference]
        visited: set[MetricReference] = set()
        while pending:
            current = pending.pop()
            if current in visited:
                continue
            visited.add(current)
            metric = self._metric_lookup.get_metric(current)
            if metric.type is MetricType.CONVERSION:
                return True
            pending.extend(item.as_reference for item in metric.input_metrics)
        return False

    def offset_requires_input_rows(self, metric_spec: MetricSpec, properties: MetricQueryPropertySet) -> bool:
        """Decide once for both input expansion and the derived output's shift."""
        # Keep outer shifts and their predicates through custom calendars. Conversions also
        # own their shifts so predicate pushdown cannot reassign a purchase to an earlier visit.
        if (
            properties.input_offsets
            or metric_spec.custom_offset_window
            or self._has_conversion_input(metric_spec.reference)
        ):
            return True
        window = metric_spec.standard_offset_window
        grain = TimeGranularity(window.granularity) if window else metric_spec.offset_to_grain
        if grain is None:
            return False
        time_specs = self._metric_lookup.get_aggregation_time_dimension_specs(metric_spec.reference).intersection(
            properties.group_by_item_spec_set.time_dimension_specs
        )
        if not time_specs:
            return False
        if any(spec.has_custom_grain for spec in time_specs):
            # Apply standard windows to the input dates. A custom label need
            # not be a physical date from which we can subtract an interval.
            return window is not None
        anchor = self.offset_join_grain(time_specs, (grain,))
        if anchor is None:
            return True
        # Split and combined predicates must see the same hidden operands when
        # deciding which output dates qualify, including gaps filled on a spine.
        split = self.split_filters_by_aggregation_time_dimension_references(
            metric_spec.reference, metric_spec.where_filter_specs
        )
        return bool(split.output_time_filters) and any(
            not set(predicate.linkable_specs).issubset(properties.group_by_item_specs)
            for predicate in metric_spec.where_filter_specs
        )

    def input_properties_and_filters(
        self, query_element: MetricQueryElement
    ) -> tuple[MetricQueryPropertySet, tuple[WhereFilterSpec, ...]]:
        """Keep dimension-only predicates below a shift without grouping by their operands."""
        spec = query_element.metric_spec
        properties = query_element.query_properties
        if not spec.has_time_offset:
            return properties, spec.where_filter_specs
        if self.offset_requires_input_rows(spec, properties):
            return replace(properties, input_offsets=(spec,) + properties.input_offsets), ()

        split = self.split_filters_by_aggregation_time_dimension_references(spec.reference, spec.where_filter_specs)
        groups = self.resolve_group_by_specs_for_time_offset_metric_input(
            properties.group_by_item_specs,
            split.output_time_filters,
        )
        input_properties = MetricQueryPropertySet.create(groups, PredicatePushdownState.with_pushdown_disabled())
        return input_properties, split.filters_without_agg_time_dimension_references

    def resolve_group_by_specs_for_time_offset_metric_input(
        self,
        queried_group_by_specs: Iterable[LinkableInstanceSpec],
        filter_specs: Iterable[WhereFilterSpec],
    ) -> OrderedSet[LinkableInstanceSpec]:
        """Helper to get the required group-by items for inputs to a time offset metric.

        The required group-by items may be a superset of the queried group-by items because:

        * A filter may contain group-by items that are not in the query, so we must generate a query that includes
        intersection of group-by items in the query and referenced in the filters, filter the result, then re-aggregate
        to only the group-by items in the query.

        * If there are any references to a time dimension at a custom time grain, we need to get the time dimension at
        the custom grain and then map it to the custom grain.
        """
        group_by_specs_referenced_in_filters: MutableOrderedSet[LinkableInstanceSpec] = MutableOrderedSet(
            itertools.chain.from_iterable(filter_spec.linkable_specs for filter_spec in filter_specs)
        )

        required_group_by_specs: MutableOrderedSet[LinkableInstanceSpec] = MutableOrderedSet(
            itertools.chain(
                queried_group_by_specs,
                group_by_specs_referenced_in_filters,
            )
        )
        required_time_dimension_specs_with_custom_grain = tuple(
            spec
            for spec in LinkableSpecSet.create_from_specs(required_group_by_specs).time_dimension_specs
            if spec.has_custom_grain
        )

        # Custom grains require joining to their base grain, so add base grain to extraneous specs.
        if len(required_time_dimension_specs_with_custom_grain) > 0:
            required_group_by_specs.update(
                spec.with_base_grain() for spec in required_time_dimension_specs_with_custom_grain
            )

        return required_group_by_specs

    def split_filters_by_aggregation_time_dimension_references(
        self, metric_reference: MetricReference, filter_specs: Iterable[WhereFilterSpec]
    ) -> AggregationTimeDimensionFilterSplit:
        """Split filters by whether they reference aggregation time dimensions.

        The main use case is to figure out how different filters should be applied when a time-spine join is used for
        a time-offset metric.
        """
        agg_time_dimension_specs: OrderedSet[
            LinkableInstanceSpec
        ] = self._metric_lookup.get_aggregation_time_dimension_specs(metric_reference)

        filters_with_mixed_references: list[WhereFilterSpec] = []
        filters_with_only_agg_time_dimension_references: list[WhereFilterSpec] = []
        filters_without_agg_time_dimension_references: list[WhereFilterSpec] = []

        for filter_spec in filter_specs:
            agg_time_dimension_specs_in_filter = agg_time_dimension_specs.intersection(filter_spec.linkable_specs)

            if agg_time_dimension_specs_in_filter:
                if len(agg_time_dimension_specs_in_filter) == len(filter_spec.linkable_specs):
                    filters_with_only_agg_time_dimension_references.append(filter_spec)
                else:
                    filters_with_mixed_references.append(filter_spec)
            else:
                filters_without_agg_time_dimension_references.append(filter_spec)

        return AggregationTimeDimensionFilterSplit(
            filters_with_mixed_references=tuple(filters_with_mixed_references),
            filters_without_agg_time_dimension_references=tuple(filters_without_agg_time_dimension_references),
            filters_with_only_agg_time_dimension_references=tuple(filters_with_only_agg_time_dimension_references),
        )


@fast_frozen_dataclass()
class AggregationTimeDimensionFilterSplit:
    """Split based on how aggregation time dimension references appear in the filter."""

    # Filters that reference only aggregation time dimensions.
    filters_with_only_agg_time_dimension_references: AnyLengthTuple[WhereFilterSpec]
    # Filters that reference both aggregation time dimensions and other linkable specs.
    filters_with_mixed_references: AnyLengthTuple[WhereFilterSpec]
    # Filters that do not reference aggregation time dimensions, including filters with no linkable specs.
    filters_without_agg_time_dimension_references: AnyLengthTuple[WhereFilterSpec]

    @property
    def output_time_filters(self) -> tuple[WhereFilterSpec, ...]:
        """Predicates that require the shifted output date, including intact Boolean combinations."""
        return self.filters_with_only_agg_time_dimension_references + self.filters_with_mixed_references
