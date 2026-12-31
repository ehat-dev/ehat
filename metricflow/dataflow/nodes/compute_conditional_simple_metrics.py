from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Optional, Sequence, Set, Tuple

from metricflow_semantics.dag.id_prefix import IdPrefix, StaticIdPrefix
from metricflow_semantics.dag.mf_dag import DisplayedProperty
from metricflow_semantics.specs.instance_spec import LinkableInstanceSpec
from metricflow_semantics.specs.metric_spec import MetricSpec
from metricflow_semantics.specs.simple_metric_input_spec import SimpleMetricInputSpec
from metricflow_semantics.specs.spec_set import InstanceSpecSet
from metricflow_semantics.specs.where_filter.where_filter_spec import WhereFilterSpec
from metricflow_semantics.toolkit.visitor import VisitorOutputT
from typing_extensions import override

from metricflow.dataflow.dataflow_plan import DataflowPlanNode
from metricflow.dataflow.dataflow_plan_visitor import DataflowPlanNodeVisitor

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ConditionalSimpleMetricSpec:
    """Describes one simple metric computed via conditional aggregation inside `ComputeConditionalSimpleMetricsNode`."""

    # The output metric spec (carries element name, alias, and filter metadata).
    metric_spec: MetricSpec
    # The underlying simple-metric input to aggregate from the parent dataset.
    simple_metric_input_spec: SimpleMetricInputSpec
    # Pre-aggregation row filters evaluated inside `CASE WHEN ... THEN <col> END` (empty means unfiltered).
    filter_specs: Tuple[WhereFilterSpec, ...]
    # Optional integer fill value applied via `COALESCE(agg_expr, null_fill_value)`.
    null_fill_value: Optional[int]


@dataclass(frozen=True, eq=False)
class ComputeConditionalSimpleMetricsNode(DataflowPlanNode):
    """Computes multiple differently filtered simple metrics from one shared pre-filter source in a single pass.

    Renders a single `SELECT ... GROUP BY ...` using `AGG(CASE WHEN (<filter>) THEN <col> END)` for each
    filtered metric and an optional outer `WHERE (<group_1>) OR (<group_2>) ...` when every metric is filtered.
    """

    # Ordered conditional simple metrics to compute and project as `MetricInstance`s.
    conditional_metric_specs: Tuple[ConditionalSimpleMetricSpec, ...]
    # Linkable specs projected and grouped by in the single-pass aggregation.
    group_by_specs: InstanceSpecSet
    # Per-branch filter groups combined with `OR` in the outer `WHERE`, or `None` when any metric is unfiltered.
    union_filter_groups: Optional[Tuple[Tuple[WhereFilterSpec, ...], ...]]
    # Elements that the output metrics are aggregated to (matching `ComputeMetricsNode.aggregated_to_elements`).
    _aggregated_to_elements: Tuple[LinkableInstanceSpec, ...]

    def __post_init__(self) -> None:  # noqa: D105
        super().__post_init__()
        assert len(self.parent_nodes) == 1
        assert len(self.conditional_metric_specs) > 0

    @staticmethod
    def create(  # noqa: D102
        parent_node: DataflowPlanNode,
        conditional_metric_specs: Iterable[ConditionalSimpleMetricSpec],
        group_by_specs: InstanceSpecSet,
        union_filter_groups: Optional[Iterable[Iterable[WhereFilterSpec]]],
        aggregated_to_elements: Set[LinkableInstanceSpec],
    ) -> ComputeConditionalSimpleMetricsNode:
        normalized_groups: Optional[Tuple[Tuple[WhereFilterSpec, ...], ...]] = (
            tuple(tuple(group) for group in union_filter_groups) if union_filter_groups is not None else None
        )
        return ComputeConditionalSimpleMetricsNode(
            parent_nodes=(parent_node,),
            conditional_metric_specs=tuple(conditional_metric_specs),
            group_by_specs=group_by_specs,
            union_filter_groups=normalized_groups,
            _aggregated_to_elements=tuple(aggregated_to_elements),
        )

    @classmethod
    @override
    def id_prefix(cls) -> IdPrefix:
        return StaticIdPrefix.DATAFLOW_NODE_COMPUTE_CONDITIONAL_SIMPLE_METRICS_ID_PREFIX

    @override
    def accept(self, visitor: DataflowPlanNodeVisitor[VisitorOutputT]) -> VisitorOutputT:
        return visitor.visit_compute_conditional_simple_metrics_node(self)

    @property
    @override
    def description(self) -> str:
        return "Compute Conditional Simple Metrics"

    @property
    @override
    def displayed_properties(self) -> Sequence[DisplayedProperty]:
        displayed_properties = list(super().displayed_properties)
        displayed_properties.extend(
            DisplayedProperty("conditional_metric_spec", spec) for spec in self.conditional_metric_specs
        )
        displayed_properties.append(DisplayedProperty("group_by_specs", self.group_by_specs))
        if self.union_filter_groups is not None:
            displayed_properties.append(DisplayedProperty("union_filter_groups", self.union_filter_groups))
        return displayed_properties

    @property
    def parent_node(self) -> DataflowPlanNode:  # noqa: D102
        return self.parent_nodes[0]

    @override
    def functionally_identical(self, other_node: DataflowPlanNode) -> bool:
        if not isinstance(other_node, self.__class__):
            return False

        return (
            self.conditional_metric_specs == other_node.conditional_metric_specs
            and self.group_by_specs == other_node.group_by_specs
            and self.union_filter_groups == other_node.union_filter_groups
            and self.aggregated_to_elements == other_node.aggregated_to_elements
        )

    @override
    def with_new_parents(self, new_parent_nodes: Sequence[DataflowPlanNode]) -> ComputeConditionalSimpleMetricsNode:
        assert len(new_parent_nodes) == 1
        return ComputeConditionalSimpleMetricsNode(
            parent_nodes=(new_parent_nodes[0],),
            conditional_metric_specs=self.conditional_metric_specs,
            group_by_specs=self.group_by_specs,
            union_filter_groups=self.union_filter_groups,
            _aggregated_to_elements=self._aggregated_to_elements,
        )

    @property
    @override
    def aggregated_to_elements(self) -> Set[LinkableInstanceSpec]:
        return set(self._aggregated_to_elements)
