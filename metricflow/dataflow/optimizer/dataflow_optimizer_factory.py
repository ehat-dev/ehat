from __future__ import annotations

import logging
from collections.abc import Set
from enum import Enum
from typing import FrozenSet, List, Sequence

from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from metricflow_semantics.specs.column_assoc import ColumnAssociationResolver

from metricflow.dataflow.optimizer.common_subgraph.common_subgraph_deduplication_optimizer import (
    CommonSubgraphDeduplicationOptimizer,
)
from metricflow.dataflow.optimizer.conditional_aggregation.conditional_aggregation_optimizer import (
    ConditionalAggregationOptimizer,
)
from metricflow.dataflow.optimizer.cumulative_pre_aggregation.cumulative_pre_aggregation_optimizer import (
    CumulativePreAggregationOptimizer,
)
from metricflow.dataflow.optimizer.dataflow_plan_optimizer import DataflowPlanOptimizer
from metricflow.dataflow.optimizer.source_scan.source_scan_optimizer import SourceScanOptimizer
from metricflow.plan_conversion.to_sql_plan.dataflow_to_subquery import DataflowNodeToSqlSubqueryVisitor
from metricflow_semantic_interfaces.enum_extension import assert_values_exhausted

logger = logging.getLogger(__name__)


class DataflowPlanOptimization(Enum):
    """Enumeration of optimization types available for execution.

    Values indicate order of application. Passthrough metric evaluation is applied first as the metric evaluation plan
    is used to generate the initial dataflow plan. The resulting dataflow plan can be fed into the source scan
    optimizer, followed by cumulative pre-aggregation, common subgraph deduplication and conditional aggregation.
    """

    SOURCE_SCAN = 0
    PASSTHROUGH_METRIC_EVALUATION = 1
    CUMULATIVE_PRE_AGGREGATION = 2
    COMMON_SUBGRAPH_DEDUPLICATION = 3
    CONDITIONAL_AGGREGATION = 4

    @staticmethod
    def all_optimizations() -> FrozenSet[DataflowPlanOptimization]:
        """Convenience method for getting a set of all available optimizations."""
        return frozenset(
            (
                DataflowPlanOptimization.PASSTHROUGH_METRIC_EVALUATION,
                DataflowPlanOptimization.SOURCE_SCAN,
                DataflowPlanOptimization.CUMULATIVE_PRE_AGGREGATION,
                DataflowPlanOptimization.COMMON_SUBGRAPH_DEDUPLICATION,
                DataflowPlanOptimization.CONDITIONAL_AGGREGATION,
            )
        )

    @staticmethod
    def enabled_optimizations() -> FrozenSet[DataflowPlanOptimization]:
        """Set of DataflowPlanOptimization that are currently enabled.

        Predicate pushdown optimizer is currently disabled.
        """
        return frozenset((DataflowPlanOptimization.SOURCE_SCAN,))


class DataflowPlanOptimizerFactory:
    """Factory class for initializing an enumerated set of optimizers.

    This allows us to centralize initialization and, most importantly, share class instances with cached high cost
    processing between the DataflowPlanBuilder and the optimizer instances requiring that functionality.
    """

    def __init__(
        self,
        node_data_set_resolver: DataflowNodeToSqlSubqueryVisitor,
        semantic_manifest_lookup: SemanticManifestLookup,
        column_association_resolver: ColumnAssociationResolver,
    ) -> None:
        """Initializer.

        This collects all of the initialization requirements for the optimizers it manages.
        """
        self._node_data_set_resolver = node_data_set_resolver
        self._semantic_manifest_lookup = semantic_manifest_lookup
        self._column_association_resolver = column_association_resolver

    def get_optimizers(self, optimizations: Set[DataflowPlanOptimization]) -> Sequence[DataflowPlanOptimizer]:
        """Initializes and returns a sequence of optimizers matching the input optimization requests."""
        optimizers: List[DataflowPlanOptimizer] = []
        for optimization in sorted(list(optimizations), key=lambda x: x.value):
            if optimization is DataflowPlanOptimization.PASSTHROUGH_METRIC_EVALUATION:
                # This optimization is handled through a separate step in plan generation.
                pass
            elif optimization is DataflowPlanOptimization.SOURCE_SCAN:
                optimizers.append(SourceScanOptimizer())
            elif optimization is DataflowPlanOptimization.CUMULATIVE_PRE_AGGREGATION:
                optimizers.append(
                    CumulativePreAggregationOptimizer(
                        semantic_manifest_lookup=self._semantic_manifest_lookup,
                        node_data_set_resolver=self._node_data_set_resolver,
                        column_association_resolver=self._column_association_resolver,
                    )
                )
            elif optimization is DataflowPlanOptimization.COMMON_SUBGRAPH_DEDUPLICATION:
                optimizers.append(CommonSubgraphDeduplicationOptimizer())
            elif optimization is DataflowPlanOptimization.CONDITIONAL_AGGREGATION:
                optimizers.append(ConditionalAggregationOptimizer(self._node_data_set_resolver))
            else:
                assert_values_exhausted(optimization)

        return tuple(optimizers)
