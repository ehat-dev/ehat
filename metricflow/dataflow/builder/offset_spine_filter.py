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
from metricflow.dataflow.nodes.order_by_limit import OrderByLimitNode
from metricflow.dataflow.nodes.where_filter import WhereFilterNode

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OffsetSpineFilter:
    """An output-time predicate that must be evaluated before collapsing calendar rows."""

    predicates: tuple[WhereFilterSpec, ...]
    # Only include filter dates that the output grouping doesn't already provide.
    hidden_dates: tuple[TimeDimensionSpec, ...]
    # Dimension tuples on which the truth of the predicate depends.
    value_specs: tuple[LinkableInstanceSpec, ...]
    # Separate dimension-only restrictions can be applied to the domain before joining.
    source_predicates: tuple[WhereFilterSpec, ...]

    @staticmethod
    def create(
        predicates: Sequence[WhereFilterSpec],
        requested_dates: Sequence[TimeDimensionSpec],
        hidden_dates: tuple[TimeDimensionSpec, ...],
        source_predicates: tuple[WhereFilterSpec, ...] = (),
    ) -> OffsetSpineFilter:
        """Identify the date and fact operands without decomposing an AND/OR expression."""
        operands = dict.fromkeys(
            spec for predicate in (*predicates, *source_predicates) for spec in predicate.linkable_specs
        )
        return OffsetSpineFilter(
            predicates=tuple(predicates),
            source_predicates=source_predicates,
            hidden_dates=tuple(spec for spec in hidden_dates if spec in operands),
            value_specs=tuple(spec for spec in operands if spec not in requested_dates and spec not in hidden_dates),
        )

    def apply(
        self,
        spine: DataflowPlanNode,
        source: DataflowPlanNode,
        requested_dates: Sequence[TimeDimensionSpec],
        period_join: Optional[JoinToTimeSpineNode] = None,
    ) -> DataflowPlanNode:
        """Keep qualifying periods, optionally keyed by the dimension values of each matching fact.

        Filling needs only the eligible dates. A period-start lookup needs to also match
        the fact's dimension tuple. Use distinct tuples so the calendar never multiplies facts.
        """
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
        elif self.value_specs:
            # Filling can require dates on which no facts exist. Only hidden values need
            # this domain, since projected values can be checked on the filled rows.
            if self.source_predicates:
                source = WhereFilterNode.create(parent_node=source, filter_specs=self.source_predicates)
            if not self.predicates:
                # Only existence matters when no expression relates a value to a date.
                source = OrderByLimitNode.create(parent_node=source, order_by_specs=(), limit=1)
            values = SelectorNode.create(
                parent_node=source,
                include_specs=InstanceSpecSet.create_from_specs(self.value_specs),
                distinct=bool(self.predicates),
            )
            spine = JoinOnEntitiesNode.create(
                left_node=spine,
                join_targets=(
                    JoinDescription(
                        join_node=values,
                        join_on_entity=None,
                        join_type=SqlJoinType.CROSS_JOIN,
                        join_on_partition_dimensions=(),
                        join_on_partition_time_dimensions=(),
                    ),
                ),
            )
        if self.predicates:
            spine = WhereFilterNode.create(parent_node=spine, filter_specs=self.predicates)
        return SelectorNode.create(
            parent_node=spine,
            include_specs=InstanceSpecSet.create_from_specs(
                (*requested_dates, *self.value_specs) if period_join else requested_dates
            ),
            distinct=True,
        )
