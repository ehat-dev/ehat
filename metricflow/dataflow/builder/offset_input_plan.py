"""Plan the input dates and predicates for composed standard offsets."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Optional

from metricflow_semantics.filters.time_constraint import TimeRangeConstraint
from metricflow_semantics.specs.metric_spec import MetricSpec
from metricflow_semantics.specs.simple_metric_input_spec import JoinToTimeSpineDescription, SimpleMetricRecipe
from metricflow_semantics.specs.where_filter.where_filter_spec import WhereFilterSpec
from metricflow_semantics.sql.sql_join_type import SqlJoinType
from metricflow_semantics.time.time_period import TimePeriodAdjuster

from metricflow.dataflow.builder.custom_calendar import CustomOffsetProjection
from metricflow.dataflow.dataflow_plan import DataflowPlanNode
from metricflow.metric_evaluation.metric_query_helper import MetricQueryHelper
from metricflow_semantic_interfaces.type_enums import TimeGranularity

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ShiftedInput:
    """Inputs to aggregation and gap filling after a sequence of date shifts."""

    node: DataflowPlanNode
    # Evaluate the last shift's predicates on its output dates before aggregation.
    filters: tuple[WhereFilterSpec, ...]
    custom_projection: Optional[CustomOffsetProjection]
    # Filled groups can only use values that survived every preceding shift and filter.
    dimension_source: DataflowPlanNode


def input_offset_stages(
    recipe: SimpleMetricRecipe, input_offsets: tuple[MetricSpec, ...], query_helper: MetricQueryHelper
) -> Iterator[tuple[Optional[JoinToTimeSpineDescription], tuple[WhereFilterSpec, ...]]]:
    """Yield each shift and its remaining filters, starting with the simple metric's own input."""
    yield recipe.before_aggregation_time_spine_join_description, recipe.pre_aggregation_filter_specs
    for spec in input_offsets:
        split = query_helper.split_filters_by_aggregation_time_dimension_references(
            spec.reference, spec.where_filter_specs
        )
        # Date-only predicates can reduce the spine to distinct periods before the join.
        # Keep mixed predicates intact until both the shifted date and the fact are available.
        join = JoinToTimeSpineDescription(
            join_type=SqlJoinType.INNER,
            offset_window=spec.offset_window,
            offset_to_grain=spec.offset_to_grain,
            time_spine_filter_specs=split.filters_with_only_agg_time_dimension_references,
        )
        yield join, split.filters_without_agg_time_dimension_references + split.filters_with_mixed_references


def offset_window_constraint(
    recipe: SimpleMetricRecipe,
    input_grain: TimeGranularity,
    output_constraint: TimeRangeConstraint,
    time_period_adjuster: TimePeriodAdjuster,
) -> Optional[TimeRangeConstraint]:
    """Retain the source periods needed before a post-aggregation shift, or leave the inputs unbounded."""
    join = recipe.after_aggregation_time_spine_join_description
    window = join.standard_offset_window if join else None
    if not window or window.count <= 0 or input_grain is not TimeGranularity.DAY:
        return None
    unit = TimeGranularity(window.granularity)
    # A February lag needs all 31 January days. A cumulative window also needs
    # the history of its first lagged day, which the builder expands separately.
    if recipe.cumulative_description or unit in (TimeGranularity.MONTH, TimeGranularity.QUARTER, TimeGranularity.YEAR):
        return time_period_adjuster.expand_time_constraint_for_cumulative_metric(output_constraint, unit, window.count)
    return None
