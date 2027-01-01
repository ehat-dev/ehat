from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

from ehat_semantics.dag.ehat_dag import DisplayedProperty
from ehat_semantics.dag.id_prefix import IdPrefix, StaticIdPrefix
from ehat_semantics.filters.time_constraint import TimeRangeConstraint
from ehat_semantics.specs.time_dimension_spec import TimeDimensionSpec
from ehat_semantics.specs.time_window import TimeWindow
from ehat_semantics.specs.where_filter.where_filter_spec import WhereFilterSpec
from ehat_semantics.toolkit.visitor import VisitorOutputT

from ehat.dataflow.dataflow_plan import DataflowPlanNode
from ehat.dataflow.dataflow_plan_visitor import DataflowPlanNodeVisitor
from ehat_semantic_interfaces.type_enums import TimeGranularity


@dataclass(frozen=True, eq=False)
class JoinOverTimeRangeNode(DataflowPlanNode):
    """A node that allows for cumulative metric computation by doing a self join across a cumulative date range.

    Attributes:
        queried_agg_time_dimension_specs: Time dimension specs that will be selected from the time spine table.
        window: Time window to join over.
        grain_to_date: Indicates time range should start from the beginning of this time granularity (e.g., month to day).
        time_range_constraint: Time range to aggregate over.
        last_time_only: If set, join only the last time in the time spine that is in the time range and passes
            `time_spine_filter_specs`.
        time_spine_filter_specs: Filters on `queried_agg_time_dimension_specs` that are applied to the time spine.
        accumulate_first: If set, calculate the running totals of each group before the join. Then each time is joined to
            one row per group instead of to all earlier rows. The parent must have one row per time and group.

    An optional second parent has the distinct times of the first one. With it, the time range is matched to those few
    times, and rows are then joined with `=`. That returns the same rows, but engines are slow at joining many rows by
    range.

    An optional third parent is for a metric that keeps the first value of each period, e.g. of each month. It has the
    times of the rows, and the columns of the groups if there are any. Only the times in the time spine that can have the
    first value of a period are then joined, where a period is one combination of the other queried times.
    """

    queried_agg_time_dimension_specs: Tuple[TimeDimensionSpec, ...]
    window: Optional[TimeWindow]
    grain_to_date: Optional[TimeGranularity]
    time_range_constraint: Optional[TimeRangeConstraint]
    last_time_only: bool
    time_spine_filter_specs: Tuple[WhereFilterSpec, ...]
    accumulate_first: bool

    def __post_init__(self) -> None:  # noqa: D105
        super().__post_init__()
        assert len(self.parent_nodes) in (1, 2, 3)

    @staticmethod
    def create(  # noqa: D102
        parent_node: DataflowPlanNode,
        queried_agg_time_dimension_specs: Tuple[TimeDimensionSpec, ...],
        window: Optional[TimeWindow] = None,
        grain_to_date: Optional[TimeGranularity] = None,
        time_range_constraint: Optional[TimeRangeConstraint] = None,
        last_time_only: bool = False,
        time_spine_filter_specs: Tuple[WhereFilterSpec, ...] = (),
        source_times_node: Optional[DataflowPlanNode] = None,
        accumulate_first: bool = False,
        first_times_node: Optional[DataflowPlanNode] = None,
    ) -> JoinOverTimeRangeNode:
        if window and grain_to_date:
            raise RuntimeError(
                f"This node cannot be initialized with both window and grain_to_date set. This configuration should "
                f"have been prevented by model validation. window: {window}. grain_to_date: {grain_to_date}."
            )
        assert source_times_node is not None or first_times_node is None
        return JoinOverTimeRangeNode(
            parent_nodes=tuple(node for node in (parent_node, source_times_node, first_times_node) if node is not None),
            queried_agg_time_dimension_specs=queried_agg_time_dimension_specs,
            window=window,
            grain_to_date=grain_to_date,
            time_range_constraint=time_range_constraint,
            last_time_only=last_time_only,
            time_spine_filter_specs=time_spine_filter_specs,
            accumulate_first=accumulate_first,
        )

    @classmethod
    def id_prefix(cls) -> IdPrefix:  # noqa: D102
        return StaticIdPrefix.DATAFLOW_NODE_JOIN_SELF_OVER_TIME_RANGE_ID_PREFIX

    def accept(self, visitor: DataflowPlanNodeVisitor[VisitorOutputT]) -> VisitorOutputT:  # noqa: D102
        return visitor.visit_join_over_time_range_node(self)

    @property
    def description(self) -> str:  # noqa: D102
        return """Join Self Over Time Range"""

    @property
    def parent_node(self) -> DataflowPlanNode:  # noqa: D102
        return self.parent_nodes[0]

    @property
    def source_times_node(self) -> Optional[DataflowPlanNode]:
        """The optional second parent. See the class docstring."""
        return self.parent_nodes[1] if len(self.parent_nodes) > 1 else None

    @property
    def first_times_node(self) -> Optional[DataflowPlanNode]:
        """The optional third parent. See the class docstring."""
        return self.parent_nodes[2] if len(self.parent_nodes) > 2 else None

    @property
    def displayed_properties(self) -> Sequence[DisplayedProperty]:  # noqa: D102
        displayed_properties = tuple(super().displayed_properties)
        displayed_properties += (
            DisplayedProperty("queried_agg_time_dimension_specs", self.queried_agg_time_dimension_specs),
        )
        if self.window:
            displayed_properties += (DisplayedProperty("window", self.window),)
        if self.grain_to_date:
            displayed_properties += (DisplayedProperty("grain_to_date", self.grain_to_date),)
        if self.time_range_constraint:
            displayed_properties += (DisplayedProperty("time_range_constraint", self.time_range_constraint),)
        if self.last_time_only:
            displayed_properties += (DisplayedProperty("last_time_only", self.last_time_only),)
        if self.time_spine_filter_specs:
            displayed_properties += (DisplayedProperty("time_spine_filter_specs", self.time_spine_filter_specs),)
        if self.accumulate_first:
            displayed_properties += (DisplayedProperty("accumulate_first", self.accumulate_first),)
        return displayed_properties

    def functionally_identical(self, other_node: DataflowPlanNode) -> bool:  # noqa: D102
        return (
            isinstance(other_node, self.__class__)
            and other_node.grain_to_date == self.grain_to_date
            and other_node.window == self.window
            and other_node.time_range_constraint == self.time_range_constraint
            and other_node.queried_agg_time_dimension_specs == self.queried_agg_time_dimension_specs
            and other_node.last_time_only == self.last_time_only
            and other_node.time_spine_filter_specs == self.time_spine_filter_specs
            and other_node.accumulate_first == self.accumulate_first
        )

    def with_new_parents(self, new_parent_nodes: Sequence[DataflowPlanNode]) -> JoinOverTimeRangeNode:  # noqa: D102
        assert len(new_parent_nodes) in (1, 2, 3)
        return JoinOverTimeRangeNode.create(
            parent_node=new_parent_nodes[0],
            window=self.window,
            grain_to_date=self.grain_to_date,
            time_range_constraint=self.time_range_constraint,
            queried_agg_time_dimension_specs=self.queried_agg_time_dimension_specs,
            last_time_only=self.last_time_only,
            time_spine_filter_specs=self.time_spine_filter_specs,
            source_times_node=new_parent_nodes[1] if len(new_parent_nodes) > 1 else None,
            accumulate_first=self.accumulate_first,
            first_times_node=new_parent_nodes[2] if len(new_parent_nodes) > 2 else None,
        )
