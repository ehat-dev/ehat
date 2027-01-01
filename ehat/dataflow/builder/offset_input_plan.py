"""Plan the input dates and predicates for composed standard offsets."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Optional

from ehat_semantics.filters.time_constraint import TimeRangeConstraint
from ehat_semantics.specs.metric_spec import MetricSpec
from ehat_semantics.specs.simple_metric_input_spec import JoinToTimeSpineDescription, SimpleMetricRecipe
from ehat_semantics.specs.where_filter.where_filter_spec import WhereFilterSpec
from ehat_semantics.sql.sql_join_type import SqlJoinType
from ehat_semantics.time.time_period import TimePeriodAdjuster

from ehat.dataflow.builder.custom_calendar import CustomOffsetProjection
from ehat.dataflow.builder.simple_metric_input_spec_properties import SimpleMetricInputSpecProperties
from ehat.dataflow.dataflow_plan import DataflowPlanNode
from ehat.metric_evaluation.metric_query_helper import MetricQueryHelper
from ehat_semantic_interfaces.type_enums import TimeGranularity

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


def offset_input_constraint(
    recipe: SimpleMetricRecipe,
    spec_properties: SimpleMetricInputSpecProperties,
    output_constraint: TimeRangeConstraint,
    time_period_adjuster: TimePeriodAdjuster,
) -> Optional[TimeRangeConstraint]:
    """Return the dates that the output dates look back to, or None to leave the input unbounded.

    e.g. for the output [2020-02-10, 2020-02-29]
    * 7 days ago -> [2020-02-03, 2020-02-22]
    * 1 month ago -> [2020-01-01, 2020-01-31]
    * the start of the month -> [2020-02-01, 2020-02-29]
    """
    if spec_properties.agg_time_dimension_grain is not TimeGranularity.DAY:
        return None
    non_additive_spec = spec_properties.non_additive_dimension_spec
    if non_additive_spec and non_additive_spec.name != spec_properties.agg_time_dimension.element_name:
        # The latest row by another date can be outside of the dates.
        return None
    fill_join = recipe.after_aggregation_time_spine_join_description
    if fill_join and fill_join.join_type is SqlJoinType.LEFT_OUTER and recipe.pre_aggregation_filter_specs:
        # Dates without input are filled if the filter matches any input row, and that can be on any date.
        return None
    join = recipe.before_aggregation_time_spine_join_description or fill_join
    if join is None:
        return None
    if join.offset_to_grain is not None:
        return TimeRangeConstraint(
            start_time=time_period_adjuster.adjust_to_start_of_period(
                join.offset_to_grain, output_constraint.start_time
            ),
            end_time=output_constraint.end_time,
        )
    window = join.standard_offset_window
    if window is None or window.count <= 0:
        return None
    unit = TimeGranularity(window.granularity)
    shifted = time_period_adjuster.shift_time_constraint_back(output_constraint, unit, window.count)
    if shifted is not None and unit > TimeGranularity.WEEK:
        # Months have unequal lengths: a February lag needs all 31 January days.
        return time_period_adjuster.expand_time_constraint_to_fill_granularity(shifted, TimeGranularity.MONTH)
    return shifted
