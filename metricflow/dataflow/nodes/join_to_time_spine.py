from __future__ import annotations

from abc import ABC
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

from metricflow_semantics.dag.id_prefix import IdPrefix, StaticIdPrefix
from metricflow_semantics.dag.mf_dag import DisplayedProperty
from metricflow_semantics.specs.instance_spec import LinkableInstanceSpec
from metricflow_semantics.specs.time_dimension_spec import TimeDimensionSpec
from metricflow_semantics.specs.time_window import TimeWindow
from metricflow_semantics.sql.sql_join_type import SqlJoinType
from metricflow_semantics.toolkit.visitor import VisitorOutputT

from metricflow.dataflow.dataflow_plan import DataflowPlanNode
from metricflow.dataflow.dataflow_plan_visitor import DataflowPlanNodeVisitor
from metricflow_semantic_interfaces.type_enums import TimeGranularity


@dataclass(frozen=True, eq=False)
class JoinToTimeSpineNode(DataflowPlanNode, ABC):
    """Join parent dataset to time spine dataset.

    Attributes:
        requested_agg_time_dimension_specs: Time dimensions requested in the query.
        filter_time_dimension_specs: Shifted columns needed only for filtering, not for selecting period starts.
        join_type: Join type to use when joining to time spine.
        join_on_time_dimension_specs: The full unshifted time key, or a single anchor for an offset.
        standard_offset_window: Time window to offset the parent dataset by when joining to time spine.
            Only standard granularities are accepted for standard_offset_window in this node.
        offset_to_grain: Granularity period to offset the parent dataset to when joining to time spine.
    """

    time_spine_node: DataflowPlanNode
    metric_source_node: DataflowPlanNode
    requested_agg_time_dimension_specs: Sequence[TimeDimensionSpec]
    join_on_time_dimension_specs: Tuple[TimeDimensionSpec, ...]
    join_type: SqlJoinType
    standard_offset_window: Optional[TimeWindow]
    offset_to_grain: Optional[TimeGranularity]
    filter_time_dimension_specs: Tuple[TimeDimensionSpec, ...] = ()
    # A filtered period can start on a different date than the filter day.
    period_start_spec: Optional[TimeDimensionSpec] = None
    # Match the fact to an eligible period for its own dimension tuple.
    period_value_specs: Tuple[LinkableInstanceSpec, ...] = ()
    # Assign each fact once to a filtered calendar group, even across unequal months.
    shift_fact_date: bool = False

    def __post_init__(self) -> None:  # noqa: D105
        super().__post_init__()

        assert not (
            self.standard_offset_window and self.offset_to_grain
        ), "Can't set both standard_offset_window and offset_to_grain when joining to time spine. Choose one or the other."
        assert (
            len(self.requested_agg_time_dimension_specs) > 0
        ), "Must have at least one value in requested_agg_time_dimension_specs for JoinToTimeSpineNode."
        assert self.join_on_time_dimension_specs, "A time spine join requires at least one time key."
        if self.standard_offset_window or self.offset_to_grain:
            assert len(self.join_on_time_dimension_specs) == 1, "Shifted time spine joins require a single anchor."
        if self.standard_offset_window and not self.standard_offset_window.is_standard_granularity:
            raise RuntimeError(
                f"JoinToTimeSpineNode should not accept a custom standard_offset_window. Got: {self.standard_offset_window}"
            )

    @staticmethod
    def create(  # noqa: D102
        metric_source_node: DataflowPlanNode,
        time_spine_node: DataflowPlanNode,
        requested_agg_time_dimension_specs: Sequence[TimeDimensionSpec],
        join_on_time_dimension_specs: Sequence[TimeDimensionSpec],
        join_type: SqlJoinType,
        standard_offset_window: Optional[TimeWindow] = None,
        offset_to_grain: Optional[TimeGranularity] = None,
        filter_time_dimension_specs: Sequence[TimeDimensionSpec] = (),
        period_start_spec: Optional[TimeDimensionSpec] = None,
        period_value_specs: Tuple[LinkableInstanceSpec, ...] = (),
        shift_fact_date: bool = False,
    ) -> JoinToTimeSpineNode:
        return JoinToTimeSpineNode(
            parent_nodes=(metric_source_node, time_spine_node),
            metric_source_node=metric_source_node,
            time_spine_node=time_spine_node,
            requested_agg_time_dimension_specs=tuple(requested_agg_time_dimension_specs),
            join_on_time_dimension_specs=tuple(join_on_time_dimension_specs),
            join_type=join_type,
            standard_offset_window=standard_offset_window,
            offset_to_grain=offset_to_grain,
            shift_fact_date=shift_fact_date,
            period_value_specs=period_value_specs,
            period_start_spec=period_start_spec,
            filter_time_dimension_specs=tuple(filter_time_dimension_specs),
        )

    @classmethod
    def id_prefix(cls) -> IdPrefix:  # noqa: D102
        return StaticIdPrefix.DATAFLOW_NODE_JOIN_TO_TIME_SPINE_ID_PREFIX

    def accept(self, visitor: DataflowPlanNodeVisitor[VisitorOutputT]) -> VisitorOutputT:  # noqa: D102
        return visitor.visit_join_to_time_spine_node(self)

    @property
    def description(self) -> str:  # noqa: D102
        return """Join to Time Spine Dataset"""

    @property
    def displayed_properties(self) -> Sequence[DisplayedProperty]:  # noqa: D102
        props = tuple(super().displayed_properties) + (
            DisplayedProperty("requested_agg_time_dimension_specs", self.requested_agg_time_dimension_specs),
            *(DisplayedProperty("join_on_time_dimension_spec", spec) for spec in self.join_on_time_dimension_specs),
            DisplayedProperty("join_type", self.join_type),
        )
        if self.standard_offset_window:
            props += (DisplayedProperty("standard_offset_window", self.standard_offset_window),)
        if self.offset_to_grain:
            props += (DisplayedProperty("offset_to_grain", self.offset_to_grain),)
        if self.filter_time_dimension_specs:
            props += (DisplayedProperty("filter_time_dimension_specs", self.filter_time_dimension_specs),)
        if self.period_start_spec:
            props += (DisplayedProperty("period_start_spec", self.period_start_spec),)
        if self.period_value_specs:
            props += (DisplayedProperty("period_value_specs", self.period_value_specs),)
        if self.shift_fact_date:
            props += (DisplayedProperty("shift_fact_date", self.shift_fact_date),)
        return props

    def functionally_identical(self, other_node: DataflowPlanNode) -> bool:  # noqa: D102
        return (
            isinstance(other_node, self.__class__)
            and other_node.standard_offset_window == self.standard_offset_window
            and other_node.offset_to_grain == self.offset_to_grain
            and other_node.requested_agg_time_dimension_specs == self.requested_agg_time_dimension_specs
            and other_node.join_on_time_dimension_specs == self.join_on_time_dimension_specs
            and other_node.filter_time_dimension_specs == self.filter_time_dimension_specs
            and other_node.period_start_spec == self.period_start_spec
            and other_node.period_value_specs == self.period_value_specs
            and other_node.shift_fact_date == self.shift_fact_date
            and other_node.join_type == self.join_type
        )

    def with_new_parents(self, new_parent_nodes: Sequence[DataflowPlanNode]) -> JoinToTimeSpineNode:  # noqa: D102
        assert len(new_parent_nodes) == 2
        metric_source_node = new_parent_nodes[0]
        time_spine_node = new_parent_nodes[1]
        return JoinToTimeSpineNode.create(
            metric_source_node=metric_source_node,
            time_spine_node=time_spine_node,
            requested_agg_time_dimension_specs=self.requested_agg_time_dimension_specs,
            standard_offset_window=self.standard_offset_window,
            offset_to_grain=self.offset_to_grain,
            shift_fact_date=self.shift_fact_date,
            period_value_specs=self.period_value_specs,
            period_start_spec=self.period_start_spec,
            filter_time_dimension_specs=self.filter_time_dimension_specs,
            join_type=self.join_type,
            join_on_time_dimension_specs=self.join_on_time_dimension_specs,
        )
