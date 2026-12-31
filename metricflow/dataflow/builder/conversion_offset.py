from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Optional

from metricflow_semantics.errors.error_classes import UnableToSatisfyQueryError
from metricflow_semantics.filters.time_constraint import TimeRangeConstraint
from metricflow_semantics.specs.metric_spec import MetricSpec
from metricflow_semantics.specs.time_dimension_spec import TimeDimensionSpec

from metricflow.metric_evaluation.metric_query_helper import AggregationTimeDimensionFilterSplit
from metricflow_semantic_interfaces.type_enums import TimeGranularity

logger = logging.getLogger(__name__)


def validate_conversion_offset(
    metric_spec: MetricSpec,
    time_specs: Sequence[TimeDimensionSpec],
    time_range_constraint: Optional[TimeRangeConstraint],
    filters: AggregationTimeDimensionFilterSplit,
) -> None:
    """Check that the shift and the date filters preserve whole buckets of the completed rate."""
    window = metric_spec.standard_offset_window
    offset_grain = TimeGranularity(window.granularity) if window else metric_spec.offset_to_grain
    result_grain = min((spec.base_granularity for spec in time_specs if spec.base_granularity), default=None)

    # A hidden month is constant within a day, but can split a week. We cannot
    # reaggregate a finished conversion rate to remove the extra grouping key.
    filtered_dates = tuple(
        spec
        for predicate in filters.filters_with_only_agg_time_dimension_references
        for spec in predicate.linkable_spec_set.time_dimension_specs
    )
    required_dates = (*time_specs, *filtered_dates)
    grains = {spec.base_granularity for spec in required_dates if spec.base_granularity}
    if offset_grain:
        grains.add(offset_grain)
    if (
        result_grain is None
        or offset_grain is None
        or min(grains) < result_grain
        or (result_grain is TimeGranularity.WEEK and max(grains) > result_grain)
        or any(spec.has_custom_grain for spec in required_dates)
        or any(
            spec.date_part
            and (result_grain is TimeGranularity.WEEK or result_grain not in spec.date_part.compatible_granularities)
            for spec in required_dates
        )
    ):
        raise UnableToSatisfyQueryError(
            "Offset conversion metrics require a standard time grain aligned with and at least as fine as the offset."
        )
    if time_range_constraint and not any(
        spec.is_metric_time and spec.base_granularity == result_grain for spec in time_specs
    ):
        raise UnableToSatisfyQueryError("Bounded conversion offsets require metric_time at the finest queried grain.")

    if filters.filters_with_mixed_references:
        # The date applies after the shift and the column applies before it, so one expression can't do both.
        raise UnableToSatisfyQueryError("Filter a shifted conversion on dates and other columns separately.")
