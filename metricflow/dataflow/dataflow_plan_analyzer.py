from __future__ import annotations

import logging
from collections import defaultdict
from typing import Dict, Set

from metricflow_semantics.toolkit.collections.ordered_set import MutableOrderedSet, OrderedSet
from typing_extensions import override

from metricflow.dataflow.dataflow_plan import DataflowPlan, DataflowPlanNode
from metricflow.dataflow.dataflow_plan_visitor import DataflowPlanNodeVisitorWithDefaultHandler
from metricflow.dataflow.nodes.add_generated_uuid import AddGeneratedUuidColumnNode
from metricflow.dataflow.nodes.offset_base_grain_by_custom_grain import OffsetBaseGrainByCustomGrainNode
from metricflow.dataflow.nodes.offset_custom_granularity import OffsetCustomGranularityNode

logger = logging.getLogger(__name__)


class _IsDirectCteDisallowedNodeVisitor(DataflowPlanNodeVisitorWithDefaultHandler[bool]):
    """Returns True for individual nodes that should never themselves be materialized as a top-level CTE.

    Unlike upward propagation (which would disable `main`'s existing default CTE sharing for computed conversion
    metrics referenced both directly and in derived metrics), this excludes only direct promotion of:
      - `AddGeneratedUuidColumnNode`: raw per-row UUID generation.
      - `OffsetBaseGrainByCustomGrainNode` / `OffsetCustomGranularityNode`: nodes that embed internal `cte_sources`.
    """

    @override
    def _default_handler(self, node: DataflowPlanNode) -> bool:
        return False

    @override
    def visit_add_generated_uuid_column_node(self, node: AddGeneratedUuidColumnNode) -> bool:
        return True

    @override
    def visit_offset_base_grain_by_custom_grain_node(self, node: OffsetBaseGrainByCustomGrainNode) -> bool:
        return True

    @override
    def visit_offset_custom_granularity_node(self, node: OffsetCustomGranularityNode) -> bool:
        return True


class DataflowPlanAnalyzer:
    """Analyze higher-order properties of a dataflow plan."""

    @staticmethod
    def find_common_branches(dataflow_plan: DataflowPlan) -> OrderedSet[DataflowPlanNode]:
        """Find nodes that represent common branches in the plan DAG.

        A reachable node needs a CTE iff it is referenced by two or more parent slots across all nodes
        reachable from `sink_node` (in-degree >= 2 in the reachable subgraph) and is not itself a
        direct CTE-disallowed node (`AddGeneratedUuidColumnNode`, `OffsetBaseGrainByCustomGrainNode`,
        or `OffsetCustomGranularityNode`). Evaluating in-degree in a single O(V + E) memoized traversal
        discovers all shared roots at every nesting depth without exponential path re-traversal on
        diamond DAGs while preserving default CTE sharing for shared computed metrics (including
        conversion metrics reused by derived metrics).
        """
        disallowed_visitor = _IsDirectCteDisallowedNodeVisitor()
        in_degree: Dict[DataflowPlanNode, int] = defaultdict(int)
        visited: Set[DataflowPlanNode] = set()
        traversal_order: MutableOrderedSet[DataflowPlanNode] = MutableOrderedSet()

        def _visit(node: DataflowPlanNode) -> None:
            if node in visited:
                return
            visited.add(node)
            traversal_order.add(node)
            for parent_node in node.parent_nodes:
                in_degree[parent_node] += 1
                _visit(parent_node)

        _visit(dataflow_plan.sink_node)

        common_branches: MutableOrderedSet[DataflowPlanNode] = MutableOrderedSet()
        for node in traversal_order:
            if in_degree[node] > 1 and not node.accept(disallowed_visitor):
                common_branches.add(node)
        return common_branches
