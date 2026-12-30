from __future__ import annotations

import logging
from dataclasses import replace

from metricflow_semantics.errors.error_classes import UnableToSatisfyQueryError
from metricflow_semantics.specs.simple_metric_input_spec import SimpleMetricRecipe

from metricflow.metric_evaluation.metric_query_helper import MetricQueryHelper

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
