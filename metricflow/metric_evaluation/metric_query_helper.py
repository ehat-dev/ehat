from __future__ import annotations

import itertools
import logging
from collections.abc import Iterable
from typing import Optional

from metricflow_semantics.model.semantics.metric_lookup import MetricLookup
from metricflow_semantics.specs.instance_spec import LinkableInstanceSpec
from metricflow_semantics.specs.linkable_spec_set import LinkableSpecSet
from metricflow_semantics.specs.simple_metric_input_spec import JoinToTimeSpineDescription
from metricflow_semantics.specs.time_dimension_spec import TimeDimensionSpec
from metricflow_semantics.specs.where_filter.where_filter_spec import WhereFilterSpec
from metricflow_semantics.toolkit.collections.ordered_set import MutableOrderedSet, OrderedSet
from metricflow_semantics.toolkit.dataclass_helpers import fast_frozen_dataclass
from metricflow_semantics.toolkit.mf_type_aliases import AnyLengthTuple

from metricflow_semantic_interfaces.references import MetricReference
from metricflow_semantic_interfaces.type_enums import TimeGranularity

logger = logging.getLogger(__name__)


@fast_frozen_dataclass()
class OffsetInputAlignment:
    """How to line up unaggregated inputs with their output calendar."""

    # Use the source's base grain if no bucket anchor can represent the shift.
    join_grain: Optional[TimeGranularity] = None
    # Output dates needed to evaluate filters after the time spine join.
    filter_time_specs: tuple[TimeDimensionSpec, ...] = ()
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
        filter_time_specs: tuple[TimeDimensionSpec, ...] = (),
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
        grains.update(spec.base_granularity for spec in filter_time_specs if spec.base_granularity)
        # A weekday can vary within a month. A week can even span two calendar years.
        if any(
            spec.date_part and (anchor is TimeGranularity.WEEK or anchor not in spec.date_part.compatible_granularities)
            for spec in (*specs, *filter_time_specs)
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
        first_join: JoinToTimeSpineDescription,
    ) -> OffsetInputAlignment:
        """Choose an anchor for the unaggregated facts and the direction of the calendar shift."""
        window = first_join.standard_offset_window
        if not window or any(spec.has_custom_grain for spec in queried_specs):
            return OffsetInputAlignment()

        grains = (TimeGranularity(window.granularity),)
        hidden = tuple(spec for spec in required_specs if spec not in queried_specs and not spec.has_custom_grain)
        # A hidden month can restrict a yearly total, but it must not replace the
        # daily lookups used when the visible groups cannot anchor the shift.
        visible_grain = cls.offset_join_grain(queried_specs, grains)
        # Months have unequal lengths. In a total for a week or longer, shift each fact forward once. Looking
        # back from March 28-31 would count February 28 four times. Daily output still shows one lookup per day.
        shift_fact_date = grains[0] > TimeGranularity.WEEK and all(
            TimeGranularity.MONTH in spec.date_part.compatible_granularities
            if spec.date_part
            else spec.base_granularity is not None and spec.base_granularity > TimeGranularity.DAY
            for spec in queried_specs
        )
        if visible_grain is None:
            return OffsetInputAlignment(filter_time_specs=hidden, shift_fact_date=shift_fact_date)

        return OffsetInputAlignment(
            join_grain=cls.offset_join_grain((*queried_specs, *hidden), grains),
            filter_time_specs=hidden,
            shift_fact_date=shift_fact_date,
        )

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
