from __future__ import annotations

import logging
from collections.abc import Sequence

from metricflow_semantics.errors.error_classes import UnableToSatisfyQueryError
from metricflow_semantics.specs.metric_spec import MetricSpec
from metricflow_semantics.specs.time_dimension_spec import TimeDimensionSpec

from metricflow.metric_evaluation.metric_query_helper import AggregationTimeDimensionFilterSplit, MetricQueryHelper
from metricflow_semantic_interfaces.type_enums import TimeGranularity

logger = logging.getLogger(__name__)


def validate_conversion_offset(
    metric_spec: MetricSpec,
    time_specs: Sequence[TimeDimensionSpec],
    filters: AggregationTimeDimensionFilterSplit,
) -> None:
    """Check that the shift and the date filters preserve whole buckets of the completed rate."""
    window = metric_spec.standard_offset_window
    offset_grain = TimeGranularity(window.granularity) if window else metric_spec.offset_to_grain
    time_filters = filters.filters_with_only_agg_time_dimension_references
    anchor = MetricQueryHelper.offset_join_grain(time_specs, (offset_grain,), time_filters) if offset_grain else None
    if (
        anchor is None
        or not any(spec.base_granularity == anchor for spec in time_specs)
        or any(spec.has_custom_grain for spec in time_specs)
        or any(predicate.linkable_spec_set.time_dimension_specs_with_custom_grain for predicate in time_filters)
    ):
        raise UnableToSatisfyQueryError(
            "Offset conversion metrics require a standard time grain aligned with and at least as fine as the offset."
        )
    if filters.filters_with_mixed_references:
        # The date applies after the shift and the column applies before it, so one expression can't do both.
        raise UnableToSatisfyQueryError("Filter a shifted conversion on dates and other columns separately.")
