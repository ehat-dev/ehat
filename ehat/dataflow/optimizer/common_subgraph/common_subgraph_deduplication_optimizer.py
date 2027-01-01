from __future__ import annotations

import logging
from collections import defaultdict
from typing import Dict, List, Tuple, Type

from ehat_semantics.dag.ehat_dag import DagId
from ehat_semantics.dag.id_prefix import StaticIdPrefix
from ehat_semantics.sql.deterministic_sql import is_deterministic_sql
from ehat_semantics.toolkit.ehat_logging.lazy_formattable import LazyFormat
from typing_extensions import override

from ehat.dataflow.dataflow_plan import DataflowPlan, DataflowPlanNode
from ehat.dataflow.dataflow_plan_visitor import DataflowPlanNodeVisitorWithDefaultHandler
from ehat.dataflow.nodes.add_generated_uuid import AddGeneratedUuidColumnNode
from ehat.dataflow.nodes.compute_metrics import ComputeMetricsNode
from ehat.dataflow.nodes.join_to_each import JoinToEachNode
from ehat.dataflow.nodes.offset_base_grain_by_custom_grain import OffsetBaseGrainByCustomGrainNode
from ehat.dataflow.nodes.offset_custom_granularity import OffsetCustomGranularityNode
from ehat.dataflow.nodes.where_filter import WhereFilterNode
from ehat.dataflow.optimizer.dataflow_plan_optimizer import DataflowPlanOptimizer

logger = logging.getLogger(__name__)


class CommonSubgraphDeduplicationOptimizer(
    DataflowPlanNodeVisitorWithDefaultHandler[DataflowPlanNode],
    DataflowPlanOptimizer,
):
    """Canonicalizes structurally identical deterministic subgraphs in a `DataflowPlan` (bottom-up hash-consing).

    `DataflowPlanAnalyzer.find_common_branches` identifies shared CTE candidates by Python node identity.
    When two branches independently construct functionally identical subgraphs (for example, unconstrained
    period-over-period `offset_window` metrics, multi-offset derived metrics, or sibling cumulative
    pre-aggregation branches when combined with `CUMULATIVE_PRE_AGGREGATION`), this pass merges those
    structurally identical nodes into a single shared `DataflowPlanNode` instance so
    `DataflowNodeToSqlCteVisitor` automatically emits one shared aggregated CTE.

    Note on `ReadSqlSourceNode`: `ReadSqlSourceNode.functionally_identical` compares `SqlDataSet` by object
    identity, which naturally shares reads constructed from `SourceNodeSet` for the same semantic model.

    Subgraphs containing any of the following are marked non-shareable (their deterministic parents are still
    deduplicated, but neither these nodes nor their descendants are merged by this pass):
      - `AddGeneratedUuidColumnNode`: non-deterministic UUID generation must remain per-branch.
      - `OffsetBaseGrainByCustomGrainNode` & `OffsetCustomGranularityNode`: embed internal `cte_sources`
        during SQL conversion, so enclosing them in a shared top-level CTE would emit nested `WITH` clauses.
      - `WhereFilterNode` with non-deterministic/opaque SQL expressions (e.g. `random()`, `nextval(...)`,
        Snowflake `seq.NEXTVAL`, or named functions/macros).
      - `ComputeMetricsNode`: may evaluate arbitrary derived SQL `expr` text (e.g. volatile expressions);
        shared simple metric aggregations live below `ComputeMetricsNode` on `AggregateSimpleMetricInputsNode`.
    """

    def __init__(self) -> None:
        """Initializer."""
        self._visited: Dict[DataflowPlanNode, DataflowPlanNode] = {}
        self._is_non_shareable: Dict[DataflowPlanNode, bool] = {}
        self._canonical_buckets: Dict[
            Tuple[Type[DataflowPlanNode], Tuple[DataflowPlanNode, ...]],
            List[DataflowPlanNode],
        ] = defaultdict(list)

    def _deduplicate_parents_only(self, node: DataflowPlanNode) -> DataflowPlanNode:
        """Deduplicate `node`'s parents, mark the result non-shareable, and do not merge `node` itself."""
        memoized = self._visited.get(node)
        if memoized is not None:
            return memoized

        deduped_parents = tuple(parent.accept(self) for parent in node.parent_nodes)
        result = node if deduped_parents == tuple(node.parent_nodes) else node.with_new_parents(deduped_parents)
        self._visited[node] = result
        self._is_non_shareable[result] = True
        return result

    @override
    def _default_handler(self, node: DataflowPlanNode) -> DataflowPlanNode:
        memoized = self._visited.get(node)
        if memoized is not None:
            return memoized

        deduped_parents = tuple(parent.accept(self) for parent in node.parent_nodes)
        # Rebuild `candidate` with canonical parents BEFORE calling `functionally_identical` so any node
        # whose equality inspects `parent_nodes` compares against canonical parent instances.
        candidate = node if deduped_parents == tuple(node.parent_nodes) else node.with_new_parents(deduped_parents)

        # Propagate non-shareability upward so consumers of UUID, embedded-CTE offset, or volatile nodes
        # are never merged into a shared CTE.
        if any(self._is_non_shareable.get(parent, False) for parent in deduped_parents):
            self._visited[node] = candidate
            self._is_non_shareable[candidate] = True
            return candidate

        bucket_key = (candidate.__class__, deduped_parents)
        bucket = self._canonical_buckets[bucket_key]
        for existing in bucket:
            if existing.functionally_identical(candidate):
                self._visited[node] = existing
                return existing

        bucket.append(candidate)
        self._visited[node] = candidate
        self._is_non_shareable[candidate] = False
        return candidate

    @override
    def visit_add_generated_uuid_column_node(self, node: AddGeneratedUuidColumnNode) -> DataflowPlanNode:
        return self._deduplicate_parents_only(node)

    @override
    def visit_offset_base_grain_by_custom_grain_node(self, node: OffsetBaseGrainByCustomGrainNode) -> DataflowPlanNode:
        return self._deduplicate_parents_only(node)

    @override
    def visit_offset_custom_granularity_node(self, node: OffsetCustomGranularityNode) -> DataflowPlanNode:
        return self._deduplicate_parents_only(node)

    @override
    def visit_compute_metrics_node(self, node: ComputeMetricsNode) -> DataflowPlanNode:
        return self._deduplicate_parents_only(node)

    @override
    def visit_where_constraint_node(self, node: WhereFilterNode) -> DataflowPlanNode:
        filter_sqls = (
            sql
            for filter_spec in node.filter_specs
            for sql in (filter_spec.where_sql, *(match.condition_sql for match in filter_spec.exists_matches))
            if sql is not None
        )
        if not all(is_deterministic_sql(filter_sql) for filter_sql in filter_sqls):
            return self._deduplicate_parents_only(node)
        return self._default_handler(node)

    @override
    def visit_join_to_each_node(self, node: JoinToEachNode) -> DataflowPlanNode:
        condition_sql = node.each.rows.condition_sql
        if condition_sql is not None and not is_deterministic_sql(condition_sql):
            return self._deduplicate_parents_only(node)
        return self._default_handler(node)

    @override
    def optimize(self, dataflow_plan: DataflowPlan) -> DataflowPlan:
        self._visited = {}
        self._is_non_shareable = {}
        self._canonical_buckets = defaultdict(list)

        deduplicated_sink = dataflow_plan.sink_node.accept(self)
        optimized_plan = DataflowPlan(
            plan_id=DagId.from_id_prefix(StaticIdPrefix.OPTIMIZED_DATAFLOW_PLAN_PREFIX),
            sink_nodes=[deduplicated_sink],
        )

        # Log O(V + E) counts/IDs instead of `structure_text()`, which expands diamond DAGs exponentially.
        logger.debug(
            LazyFormat(
                "Optimized dataflow plan with CommonSubgraphDeduplicationOptimizer",
                original_node_count=dataflow_plan.node_count,
                optimized_node_count=optimized_plan.node_count,
                sink_node_id=deduplicated_sink.node_id,
            )
        )

        return optimized_plan
