from __future__ import annotations

import logging
from collections.abc import Sequence, Set
from dataclasses import replace

from metricflow_semantics.errors.error_classes import UnableToSatisfyQueryError
from metricflow_semantics.specs.linkable_spec_set import LinkableSpecSet
from metricflow_semantics.specs.metric_spec import MetricSpec
from metricflow_semantics.specs.simple_metric_input_spec import SimpleMetricRecipe
from metricflow_semantics.specs.time_dimension_spec import TimeDimensionSpec

from metricflow.dataflow.builder.offset_spine_filter import OffsetSpineFilter
from metricflow.metric_evaluation.metric_query_helper import AggregationTimeDimensionFilterSplit, MetricQueryHelper
from metricflow_semantic_interfaces.type_enums import TimeGranularity

logger = logging.getLogger(__name__)


def conversion_aggregation_recipes(
    recipe: SimpleMetricRecipe, base_recipe: SimpleMetricRecipe, query_helper: MetricQueryHelper
) -> tuple[SimpleMetricRecipe, SimpleMetricRecipe]:
    """Return the opportunity and attributed-event recipes after consuming purchase filters."""
    matched = replace(recipe, pre_aggregation_filter_specs=(), deferred_filter_specs=())
    spine_join = recipe.after_aggregation_time_spine_join_description
    if not spine_join:
        return base_recipe, matched

    # A filled calendar follows the opportunity date, never the purchase date.
    filters = query_helper.split_filters_by_aggregation_time_dimension_references(
        metric_reference=base_recipe.simple_metric_input.metric_reference,
        filter_specs=base_recipe.pre_aggregation_filter_specs,
    )
    if any(
        not set(predicate.linkable_specs).issubset(recipe.queried_linkable_specs)
        for predicate in filters.filters_with_mixed_references
    ):
        raise UnableToSatisfyQueryError("Mixed filters on filled conversions must reference grouped dimensions.")
    calendar = replace(spine_join, time_spine_filter_specs=filters.filters_with_only_agg_time_dimension_references)
    deferred = filters.filters_with_mixed_references + tuple(
        predicate
        for predicate in filters.filters_without_agg_time_dimension_references
        if set(predicate.linkable_specs).issubset(recipe.queried_linkable_specs)
    )
    # Only dates shared by both inputs can be synthesized from the opportunity date.
    # A February booking can be paid in March. Preserve the actual payment month.
    shared_dates = set(base_recipe.queried_agg_time_dimension_specs).intersection(
        recipe.queried_agg_time_dimension_specs
    )
    if not set(base_recipe.queried_linkable_specs).issubset(shared_dates):
        if not base_recipe.after_aggregation_time_spine_join_description:
            base_recipe = replace(
                base_recipe, after_aggregation_time_spine_join_description=calendar, deferred_filter_specs=deferred
            )
        return base_recipe, replace(matched, after_aggregation_time_spine_join_description=None)

    return base_recipe, replace(
        matched, after_aggregation_time_spine_join_description=calendar, deferred_filter_specs=deferred
    )


def conversion_offset_filter(
    metric_spec: MetricSpec,
    time_specs: Sequence[TimeDimensionSpec],
    filters: AggregationTimeDimensionFilterSplit,
    queried_linkable_specs: LinkableSpecSet,
    aggregation_dates: Set[TimeDimensionSpec],
) -> OffsetSpineFilter:
    """Check that predicates select whole shifted buckets and retain dates for mixed filters."""
    window = metric_spec.standard_offset_window
    offset_grain = TimeGranularity(window.granularity) if window else metric_spec.offset_to_grain
    # An unprojected month is constant within a day. A day within a month or
    # a month within a straddling week would require reaggregating the rate.
    output_filter = OffsetSpineFilter.create(
        predicates=filters.filters_without_agg_time_dimension_references + filters.filters_with_mixed_references,
        requested_dates=time_specs,
        hidden_dates=tuple(spec for spec in aggregation_dates if spec not in time_specs),
    )
    required_dates = (*time_specs, *output_filter.hidden_dates)
    time_filters = filters.filters_with_only_agg_time_dimension_references
    anchor = (
        MetricQueryHelper.offset_join_grain(required_dates, (offset_grain,), time_filters) if offset_grain else None
    )
    if (
        anchor is None
        or not any(spec.base_granularity == anchor for spec in time_specs)
        or any(spec.has_custom_grain for spec in required_dates)
        or any(predicate.linkable_spec_set.time_dimension_specs_with_custom_grain for predicate in time_filters)
    ):
        raise UnableToSatisfyQueryError(
            "Offset conversion metrics require a standard time grain aligned with and at least as fine as the offset."
        )
    if not set(output_filter.value_specs).issubset(queried_linkable_specs):
        raise UnableToSatisfyQueryError("Filters on shifted conversion results must reference grouped dimensions.")
    return output_filter
