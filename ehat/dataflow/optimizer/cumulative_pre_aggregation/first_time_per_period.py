from __future__ import annotations

import logging
from typing import List, Optional

import sqlglot
from ehat_semantics.specs.column_assoc import ColumnAssociationResolver
from ehat_semantics.specs.spec_set import InstanceSpecSet
from ehat_semantics.specs.where_filter.where_filter_spec import WhereFilterSpec
from ehat_semantics.sql.sql_join_type import SqlJoinType
from typing_extensions import override

from ehat.dataflow.dataflow_plan import DataflowPlanNode
from ehat.dataflow.dataflow_plan_visitor import DataflowPlanNodeVisitorWithDefaultHandler
from ehat.dataflow.nodes.aggregate_simple_metric_inputs import AggregateSimpleMetricInputsNode
from ehat.dataflow.nodes.compute_metrics import ComputeMetricsNode
from ehat.dataflow.nodes.filter_elements import SelectorNode
from ehat.dataflow.nodes.join_over_time import JoinOverTimeRangeNode
from ehat.dataflow.nodes.join_to_base import JoinOnEntitiesNode
from ehat.dataflow.nodes.where_filter import WhereFilterNode
from ehat.dataflow.nodes.window_reaggregation_node import WindowReaggregationNode
from ehat.dataflow.optimizer.cumulative_pre_aggregation.filter_columns import extract_unqualified_column_names

logger = logging.getLogger(__name__)


def _selects_one_time_range(where_sql: str) -> bool:
    """Return whether a filter on times of standard grains selects times without a gap between them.

    Example:
        "metric_time__day >= '2020-01-15' AND metric_time__month < '2020-04-01'" -> True
        "metric_time__day = '2020-01-15' OR metric_time__day = '2020-02-15'" -> False
    """
    conditions = [sqlglot.parse_one(where_sql)]
    while conditions:
        condition = conditions.pop()
        # `iter_expressions()` returns tuples in SQLGlot 20.
        operands = tuple(node for node in condition.find_all(sqlglot.exp.Expression) if node.parent is condition)
        if condition.key in ("and", "paren"):
            conditions.extend(operands)
        elif (
            condition.key not in ("eq", "gt", "gte", "lt", "lte", "between")
            or sum(operand.key == "column" for operand in operands) != 1
            or len(tuple(condition.find_all(sqlglot.exp.Column))) != 1
        ):
            return False
    return True


class _RangeJoinReplacer(DataflowPlanNodeVisitorWithDefaultHandler[Optional[DataflowPlanNode]]):
    """Replaces the range join below a metric, and removes the filters that only depend on the calendar.

    With `new_range_node`, the metric is returned with that range join. Without it, the rows that the metric aggregates
    are returned as they are before the range join, i.e. each row has its own time.

    `None` is returned if a step is not known to treat a row in the same way for every time that it is joined to, e.g.
    a join to a dimension that changes over time.
    """

    def __init__(
        self,
        column_association_resolver: ColumnAssociationResolver,
        new_range_node: Optional[JoinOverTimeRangeNode] = None,
    ) -> None:
        self._column_association_resolver = column_association_resolver
        self._new_range_node = new_range_node
        # The range join that was replaced.
        self.range_node: Optional[JoinOverTimeRangeNode] = None
        # The removed filters.
        self.time_filter_specs: List[WhereFilterSpec] = []
        # Whether rows are joined or filtered after the range join.
        self.changes_rows = False

    def _replace_in_first_parent(self, node: DataflowPlanNode) -> Optional[DataflowPlanNode]:
        new_parent = node.parent_nodes[0].accept(self)
        return node.with_new_parents((new_parent, *node.parent_nodes[1:])) if new_parent is not None else None

    @override
    def _default_handler(self, node: DataflowPlanNode) -> Optional[DataflowPlanNode]:
        return None

    @override
    def visit_compute_metrics_node(self, node: ComputeMetricsNode) -> Optional[DataflowPlanNode]:
        return self._replace_in_first_parent(node) if self._new_range_node else node.parent_nodes[0].accept(self)

    @override
    def visit_aggregate_simple_metric_inputs_node(
        self, node: AggregateSimpleMetricInputsNode
    ) -> Optional[DataflowPlanNode]:
        return self._replace_in_first_parent(node) if self._new_range_node else node.parent_nodes[0].accept(self)

    @override
    def visit_selector_node(self, node: SelectorNode) -> Optional[DataflowPlanNode]:
        return self._replace_in_first_parent(node) if not node.distinct else None

    @override
    def visit_join_on_entities_node(self, node: JoinOnEntitiesNode) -> Optional[DataflowPlanNode]:
        self.changes_rows = True
        if any(
            target.join_type not in (SqlJoinType.LEFT_OUTER, SqlJoinType.INNER)
            or target.validity_window is not None
            or target.join_on_partition_time_dimensions
            for target in node.join_targets
        ):
            return None
        return self._replace_in_first_parent(node)

    @override
    def visit_where_constraint_node(self, node: WhereFilterNode) -> Optional[DataflowPlanNode]:
        new_parent = node.parent_node.accept(self)
        if new_parent is None or self.range_node is None:
            return None
        range_specs = self.range_node.queried_agg_time_dimension_specs
        row_filter_specs: List[WhereFilterSpec] = []
        for filter_spec in node.filter_specs:
            specs = filter_spec.instance_spec_set.all_specs
            column_names = extract_unqualified_column_names(filter_spec.where_sql)
            if column_names is None or not column_names <= {
                self._column_association_resolver.resolve_spec(spec).column_name.lower() for spec in specs
            }:
                return None
            if not any(spec in range_specs for spec in specs):
                row_filter_specs.append(filter_spec)
            elif all(spec in range_specs for spec in specs) and _selects_one_time_range(filter_spec.where_sql):
                self.time_filter_specs.append(filter_spec)
            else:
                return None
        if not row_filter_specs:
            return new_parent
        self.changes_rows = True
        return WhereFilterNode.create(
            parent_node=new_parent, filter_specs=row_filter_specs, always_apply=node.always_apply
        )

    @override
    def visit_join_over_time_range_node(self, node: JoinOverTimeRangeNode) -> Optional[DataflowPlanNode]:
        self.range_node = node
        return self._new_range_node or node.parent_node


def join_first_time_per_period_only(
    node: WindowReaggregationNode, column_association_resolver: ColumnAssociationResolver
) -> Optional[WindowReaggregationNode]:
    """Limit the range join below `node` to the times that can have the first value of a period.

    `node` keeps the value at the first time of each period and group, e.g. the first day of each month. If a group has
    rows in the time range of a day, but not in that of the day before, then those rows are on that day. So the first
    time with a value is either the first time of the period in the calendar, or a time when the group has rows.

    This relies on a calendar without gaps, and on groups that don't depend on the time that a row is joined to. `None`
    is returned if that isn't certain. It is also returned if rows are added up by time before the range join, as
    that is already fast, and for times finer than a day.
    """
    finder = _RangeJoinReplacer(column_association_resolver)
    rows_node = node.parent_node.accept(finder)
    range_node = finder.range_node
    if rows_node is None or range_node is None or range_node.source_times_node is None:
        return None
    time_spec = node.order_by_spec
    range_specs = range_node.queried_agg_time_dimension_specs
    # A custom grain or a part of a date, e.g. the day of the week, can have days of other periods between its days.
    if time_spec not in range_specs or any(
        spec.base_granularity is None
        or spec.has_custom_grain
        or (spec != time_spec and spec.base_granularity_sort_key <= time_spec.base_granularity_sort_key)
        for spec in range_specs
    ):
        return None

    if not finder.changes_rows:
        rows_node = range_node.parent_node
    source_times_node = range_node.source_times_node
    group_specs = tuple(spec for spec in node.partition_by_specs if spec not in range_specs)
    if group_specs:
        first_times_node: DataflowPlanNode = SelectorNode.create(
            parent_node=rows_node, include_specs=InstanceSpecSet.create_from_specs((time_spec, *group_specs))
        )
    else:
        if finder.changes_rows:
            source_times_node = SelectorNode.create(
                parent_node=rows_node, include_specs=InstanceSpecSet.create_from_specs((time_spec,)), distinct=True
            )
        first_times_node = source_times_node

    replacer = _RangeJoinReplacer(
        column_association_resolver,
        new_range_node=JoinOverTimeRangeNode.create(
            parent_node=range_node.parent_node,
            queried_agg_time_dimension_specs=range_specs,
            window=range_node.window,
            grain_to_date=range_node.grain_to_date,
            time_range_constraint=range_node.time_range_constraint,
            time_spine_filter_specs=(*range_node.time_spine_filter_specs, *finder.time_filter_specs),
            source_times_node=source_times_node,
            first_times_node=first_times_node,
        ),
    )
    new_parent = node.parent_node.accept(replacer)
    return node.with_new_parents((new_parent,)) if new_parent is not None else None
