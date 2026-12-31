"""Apply intact output predicates when the calendar must be deduplicated before joining."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Optional

from metricflow_semantics.specs.instance_spec import LinkableInstanceSpec
from metricflow_semantics.specs.spec_set import InstanceSpecSet
from metricflow_semantics.specs.time_dimension_spec import TimeDimensionSpec
from metricflow_semantics.specs.where_filter.where_filter_spec import WhereFilterSpec
from metricflow_semantics.sql.sql_join_type import SqlJoinType

from metricflow.dataflow.dataflow_plan import DataflowPlanNode
from metricflow.dataflow.nodes.filter_elements import SelectorNode
from metricflow.dataflow.nodes.join_to_base import JoinDescription, JoinOnEntitiesNode
from metricflow.dataflow.nodes.join_to_time_spine import JoinToTimeSpineNode
from metricflow.dataflow.nodes.where_filter import WhereFilterNode
from metricflow.metric_evaluation.metric_query_helper import AggregationTimeDimensionFilterSplit

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OffsetSpineFilter:
    """An output-time predicate that must be evaluated before collapsing calendar rows."""

    predicates: tuple[WhereFilterSpec, ...]
    # Only include filter dates that the output grouping doesn't already provide.
    hidden_dates: tuple[TimeDimensionSpec, ...]
    # Dimension tuples on which the truth of the predicate depends.
    value_specs: tuple[LinkableInstanceSpec, ...]

    @staticmethod
    def create(
        predicates: Sequence[WhereFilterSpec],
        requested_dates: Sequence[TimeDimensionSpec],
        hidden_dates: tuple[TimeDimensionSpec, ...],
    ) -> OffsetSpineFilter:
        """Identify the date and fact operands without decomposing an AND/OR expression."""
        operands = dict.fromkeys(spec for predicate in predicates for spec in predicate.linkable_specs)
        return OffsetSpineFilter(
            predicates=tuple(predicates),
            hidden_dates=tuple(spec for spec in hidden_dates if spec in operands),
            value_specs=tuple(spec for spec in operands if spec not in requested_dates and spec not in hidden_dates),
        )

    @classmethod
    def for_period(
        cls,
        predicates: tuple[WhereFilterSpec, ...],
        requested_dates: Sequence[TimeDimensionSpec],
        hidden_dates: tuple[TimeDimensionSpec, ...],
    ) -> Optional[OffsetSpineFilter]:
        """Only predicates reading a hidden date need to run before selecting distinct periods."""
        early = tuple(predicate for predicate in predicates if set(predicate.linkable_specs).intersection(hidden_dates))
        return cls.create(early, requested_dates, hidden_dates) if early else None

    @classmethod
    def for_fill(
        cls,
        split: AggregationTimeDimensionFilterSplit,
        requested_dates: Sequence[TimeDimensionSpec],
        hidden_dates: tuple[TimeDimensionSpec, ...],
        grouped_specs: Sequence[LinkableInstanceSpec],
        has_date_filter: bool,
    ) -> Optional[OffsetSpineFilter]:
        """Keep expressions that depend on the filled group intact, even with hidden operands."""
        # Date-only predicates have already been applied to the spine by the recipe.
        predicates = list(split.output_time_filters)
        if not predicates and not has_date_filter:
            return None
        # The recipe rechecks fully projected dimension filters after filling.
        predicates.extend(
            predicate
            for predicate in split.filters_without_agg_time_dimension_references
            if not set(predicate.linkable_specs).issubset(grouped_specs)
        )
        return cls.create(predicates, requested_dates, hidden_dates) if predicates else None

    def apply(
        self,
        spine: DataflowPlanNode,
        source: DataflowPlanNode,
        requested_dates: Sequence[TimeDimensionSpec],
        period_join: Optional[JoinToTimeSpineNode] = None,
        filled_specs: Optional[InstanceSpecSet] = None,
    ) -> DataflowPlanNode:
        """Keep qualifying periods, optionally keyed by the dimension values of each matching fact.

        Use the actual grouped values on filled rows, including NULL for gaps. Only
        hidden values come from the source. Preserve each aggregate exactly once.
        """
        grouped = filled_specs.linkable_specs if filled_specs else ()
        hidden_values = tuple(spec for spec in self.value_specs if spec not in grouped)
        if self.value_specs and period_join:
            # Restrict dimension tuples to the source anchor that supplies each period.
            # This avoids pairing every listing in history with every candidate date.
            values = SelectorNode.create(
                parent_node=source,
                include_specs=InstanceSpecSet.create_from_specs(
                    (*period_join.join_on_time_dimension_specs, *self.value_specs)
                ),
                distinct=True,
            )
            spine = period_join.with_new_parents((values, spine))
        elif hidden_values:
            # Test existence once per filled row. Project only distinct hidden
            # tuples so grouped columns always resolve on the filled row.
            values = SelectorNode.create(
                parent_node=source, include_specs=InstanceSpecSet.create_from_specs(hidden_values), distinct=True
            )
            spine = JoinOnEntitiesNode.create(
                left_node=spine,
                join_targets=(
                    JoinDescription(
                        join_node=values,
                        join_on_entity=None,
                        join_type=SqlJoinType.SEMI,
                        join_on_partition_dimensions=(),
                        join_on_partition_time_dimensions=(),
                        existence_filters=self.predicates,
                    ),
                ),
            )
        if period_join or not hidden_values:
            spine = WhereFilterNode.create(
                parent_node=spine, filter_specs=self.predicates, always_apply=filled_specs is not None
            )
        return SelectorNode.create(
            parent_node=spine,
            include_specs=filled_specs
            or InstanceSpecSet.create_from_specs(
                (*requested_dates, *self.value_specs) if period_join else requested_dates
            ),
            distinct=True,
        )
