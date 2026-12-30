from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace
from typing import Optional

from metricflow_semantics.errors.error_classes import UnableToSatisfyQueryError
from metricflow_semantics.filters.time_constraint import TimeRangeConstraint
from metricflow_semantics.specs.linkable_spec_set import LinkableSpecSet
from metricflow_semantics.specs.metric_spec import MetricSpec
from metricflow_semantics.specs.simple_metric_input_spec import SimpleMetricRecipe
from metricflow_semantics.specs.time_dimension_spec import TimeDimensionSpec
from metricflow_semantics.specs.where_filter.where_filter_spec import WhereFilterSpec

from metricflow.metric_evaluation.metric_query_helper import MetricQueryHelper
from metricflow_semantic_interfaces.type_enums import TimeGranularity

logger = logging.getLogger(__name__)


def conversion_aggregation_recipe(
    recipe: SimpleMetricRecipe, base_recipe: SimpleMetricRecipe, query_helper: MetricQueryHelper
) -> SimpleMetricRecipe:
    """Remove consumed event predicates before aggregating by the matched opportunity date."""
    spine_join = recipe.after_aggregation_time_spine_join_description
    if not spine_join:
        return replace(recipe, pre_aggregation_filter_specs=())

    # A filled numerator can add dates and null dimension values. Use the opportunity's
    # filters here, keeping each mixed expression intact until the dimensions are available.
    filters = query_helper.split_filters_by_aggregation_time_dimension_references(
        metric_reference=base_recipe.simple_metric_input.metric_reference,
        filter_specs=base_recipe.pre_aggregation_filter_specs,
    )
    if any(
        not set(predicate.linkable_specs).issubset(recipe.queried_linkable_specs)
        for predicate in filters.filters_with_mixed_references
    ):
        raise UnableToSatisfyQueryError("Mixed filters on filled conversions must reference grouped dimensions.")
    return replace(
        recipe,
        pre_aggregation_filter_specs=(),
        deferred_filter_specs=filters.filters_with_mixed_references
        + tuple(
            predicate
            for predicate in filters.filters_without_agg_time_dimension_references
            if set(predicate.linkable_specs).issubset(recipe.queried_linkable_specs)
        ),
        after_aggregation_time_spine_join_description=replace(
            spine_join, time_spine_filter_specs=filters.filters_with_only_agg_time_dimension_references
        ),
    )


def validate_conversion_offset(
    metric_spec: MetricSpec,
    time_specs: Sequence[TimeDimensionSpec],
    time_range_constraint: Optional[TimeRangeConstraint],
    output_filters: Sequence[WhereFilterSpec],
    queried_linkable_specs: LinkableSpecSet,
) -> None:
    """A finished conversion rate cannot be reaggregated to remove an extra grouping key."""
    window = metric_spec.standard_offset_window
    offset_grain = TimeGranularity(window.granularity) if window else metric_spec.offset_to_grain
    grains = {spec.base_granularity for spec in time_specs if spec.base_granularity}
    result_grain = min(grains, default=None)
    if (
        result_grain is None
        or offset_grain is None
        or any(spec.has_custom_grain for spec in time_specs)
        or result_grain > offset_grain
        or any(spec.date_part and result_grain not in spec.date_part.compatible_granularities for spec in time_specs)
        # Weeks can straddle month and year boundaries, even for extracted date parts.
        or (
            result_grain is TimeGranularity.WEEK
            and (
                offset_grain is not TimeGranularity.WEEK
                or any(spec.base_granularity != result_grain for spec in time_specs)
            )
        )
    ):
        raise UnableToSatisfyQueryError(
            "Offset conversion metrics require a standard time grain aligned with and at least as fine as the offset."
        )
    if time_range_constraint and not any(
        spec.is_metric_time and spec.base_granularity == result_grain for spec in time_specs
    ):
        raise UnableToSatisfyQueryError("Bounded conversion offsets require metric_time at the finest queried grain.")
    if any(not set(predicate.linkable_specs).issubset(queried_linkable_specs) for predicate in output_filters):
        raise UnableToSatisfyQueryError("Filters on shifted conversion results must reference grouped dimensions.")
