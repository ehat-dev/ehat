from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Optional, Sequence, Set, Tuple

from ehat_semantics.dag.ehat_dag import DisplayedProperty
from ehat_semantics.dag.id_prefix import IdPrefix, StaticIdPrefix
from ehat_semantics.specs.instance_spec import LinkableInstanceSpec
from ehat_semantics.specs.metric_spec import MetricSpec
from ehat_semantics.specs.simple_metric_input_spec import SimpleMetricInputSpec
from ehat_semantics.specs.spec_set import InstanceSpecSet
from ehat_semantics.specs.where_filter.where_filter_spec import WhereFilterSpec
from ehat_semantics.toolkit.visitor import VisitorOutputT
from typing_extensions import override

from ehat.dataflow.dataflow_plan import DataflowPlanNode
from ehat.dataflow.dataflow_plan_visitor import DataflowPlanNodeVisitor

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ConditionalSimpleMetricSpec:
    """Describes one simple metric computed via conditional aggregation inside `ComputeConditionalSimpleMetricsNode`."""

    # The output metric spec (carries element name, alias, and filter metadata).
    metric_spec: MetricSpec
    # The underlying simple-metric input to aggregate from the parent dataset.
    simple_metric_input_spec: SimpleMetricInputSpec
    # Row filters evaluated inside `CASE WHEN ... THEN <col> END`, without the ones that all metrics of the node share.
    filter_specs: Tuple[WhereFilterSpec, ...]
    # Optional integer fill value applied via `COALESCE(agg_expr, null_fill_value)`.
    null_fill_value: Optional[int]


@dataclass(frozen=True, eq=False)
class ComputeConditionalSimpleMetricsNode(DataflowPlanNode):
    """Computes multiple differently filtered simple metrics from one shared pre-filter source in a single pass.

    Renders a single `SELECT ... GROUP BY ...` using `AGG(CASE WHEN (<filter>) THEN <col> END)` for each
    filtered metric. Filters that all metrics share are only in the outer `WHERE`. If every metric has other filters as
    well, the `WHERE` also has `(<filters_1>) OR (<filters_2>) ...`.
    """

    # Ordered conditional simple metrics to compute and project as `MetricInstance`s.
    conditional_metric_specs: Tuple[ConditionalSimpleMetricSpec, ...]
    # Linkable specs projected and grouped by in the single-pass aggregation.
    group_by_specs: InstanceSpecSet
    # Row filters that apply to all metrics.
    shared_filter_specs: Tuple[WhereFilterSpec, ...]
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
        shared_filter_specs: Iterable[WhereFilterSpec],
        aggregated_to_elements: Set[LinkableInstanceSpec],
    ) -> ComputeConditionalSimpleMetricsNode:
        return ComputeConditionalSimpleMetricsNode(
            parent_nodes=(parent_node,),
            conditional_metric_specs=tuple(conditional_metric_specs),
            group_by_specs=group_by_specs,
            shared_filter_specs=tuple(shared_filter_specs),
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
        if self.shared_filter_specs:
            displayed_properties.append(DisplayedProperty("shared_filter_specs", self.shared_filter_specs))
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
            and self.shared_filter_specs == other_node.shared_filter_specs
            and self.aggregated_to_elements == other_node.aggregated_to_elements
        )

    @override
    def with_new_parents(self, new_parent_nodes: Sequence[DataflowPlanNode]) -> ComputeConditionalSimpleMetricsNode:
        assert len(new_parent_nodes) == 1
        return ComputeConditionalSimpleMetricsNode(
            parent_nodes=(new_parent_nodes[0],),
            conditional_metric_specs=self.conditional_metric_specs,
            group_by_specs=self.group_by_specs,
            shared_filter_specs=self.shared_filter_specs,
            _aggregated_to_elements=self._aggregated_to_elements,
        )

    @property
    @override
    def aggregated_to_elements(self) -> Set[LinkableInstanceSpec]:
        return set(self._aggregated_to_elements)
