from __future__ import annotations

from dataclasses import dataclass
from typing import List, Mapping, Sequence, Tuple

from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from ehat_semantics.query.query_parser import EhatQueryParser
from ehat_semantics.specs.column_assoc import ColumnAssociationResolver
from ehat_semantics.specs.group_by_metric_spec import GroupByMetricSpec
from ehat_semantics.specs.query_spec import EhatQuerySpec
from ehat_semantics.time.time_spine_source import TimeSpineSource

from ehat.dataflow.dataflow_plan import DataflowPlanNode
from ehat.dataflow.nodes.metric_time_transform import MetricTimeDimensionTransformNode
from ehat.dataflow.nodes.read_sql_source import ReadSqlSourceNode
from ehat.dataset.convert_semantic_model import SemanticModelToDataSetConverter
from ehat.dataset.semantic_model_adapter import SemanticModelDataSet
from ehat_semantic_interfaces.references import TimeDimensionReference
from ehat_semantic_interfaces.type_enums import TimeGranularity


@dataclass(frozen=True)
class SourceNodeSet:
    """Contains nodes / components that are used by the `DataflowPlanBuilder` as root building blocks.

    The components in this set do not need to be dynamically generated on a per-query basis for a given semantic
    manifest.
    """

    # Semantic models without simple-metric inputs are 1:1 mapped to a ReadSqlSourceNode. Semantic models containing simple-metric inputs are
    # mapped to components with a transformation node to add `metric_time` / to support multiple aggregation time
    # dimensions. Each semantic model containing simple-metric inputs with k different aggregation time dimensions is mapped to k
    # components.
    source_nodes_for_metric_queries: Tuple[DataflowPlanNode, ...]

    # Semantic models are 1:1 mapped to a ReadSqlSourceNode.
    source_nodes_for_group_by_item_queries: Tuple[DataflowPlanNode, ...]

    # Provide the rows for `pick_one`. They are separate as they don't have all values of the entity. e.g. an order without
    # shipments has no latest shipment, so `order` has to come from another node.
    picked_row_nodes: Tuple[DataflowPlanNode, ...]

    # Provides time spines that can be used to satisfy time spine joins.
    time_spine_read_nodes: Mapping[TimeGranularity, ReadSqlSourceNode]

    # Provides time spines that can be used to satisfy metric_time without metrics.
    time_spine_metric_time_nodes: Mapping[TimeGranularity, MetricTimeDimensionTransformNode]

    @property
    def all_nodes(self) -> Sequence[DataflowPlanNode]:  # noqa: D102
        return (
            self.source_nodes_for_metric_queries
            + self.source_nodes_for_group_by_item_queries
            + self.picked_row_nodes
            + self.time_spine_metric_time_nodes_tuple
        )

    @property
    def time_spine_metric_time_nodes_tuple(self) -> Tuple[MetricTimeDimensionTransformNode, ...]:  # noqa: D102
        return tuple(self.time_spine_metric_time_nodes.values())


class SourceNodeBuilder:
    """Helps build a `SourceNodeSet` - refer to that class for more details."""

    def __init__(  # noqa: D107
        self,
        column_association_resolver: ColumnAssociationResolver,
        semantic_manifest_lookup: SemanticManifestLookup,
    ) -> None:
        self._semantic_manifest_lookup = semantic_manifest_lookup
        data_set_converter = SemanticModelToDataSetConverter(column_association_resolver, semantic_manifest_lookup)
        self.time_spine_sources = TimeSpineSource.build_standard_time_spine_sources(
            semantic_manifest_lookup.semantic_manifest
        )

        self._time_spine_read_nodes = {}
        self._time_spine_metric_time_nodes = {}
        for base_granularity, time_spine_source in self.time_spine_sources.items():
            data_set = data_set_converter.build_time_spine_source_data_set(time_spine_source)
            read_node = ReadSqlSourceNode.create(data_set)
            self._time_spine_read_nodes[base_granularity] = read_node
            self._time_spine_metric_time_nodes[base_granularity] = MetricTimeDimensionTransformNode.create(
                parent_node=read_node,
                aggregation_time_dimension_reference=TimeDimensionReference(time_spine_source.base_column),
            )

        self._query_parser = EhatQueryParser(semantic_manifest_lookup)

    def create_from_data_sets(self, data_sets: Sequence[SemanticModelDataSet]) -> SourceNodeSet:
        """Creates a `SourceNodeSet` from SemanticModelDataSets."""
        group_by_item_source_nodes: List[DataflowPlanNode] = []
        source_nodes_for_metric_queries: List[DataflowPlanNode] = []
        picked_row_nodes: List[DataflowPlanNode] = []

        lookup = self._semantic_manifest_lookup.manifest_object_lookup
        model_reference_to_simple_metric_model_lookup = {
            model_lookup.semantic_model.reference: model_lookup for model_lookup in lookup.simple_metric_model_lookups
        }
        for data_set in data_sets:
            read_node = ReadSqlSourceNode.create(data_set)
            model_reference = data_set.semantic_model_reference
            if self._semantic_manifest_lookup.semantic_model_lookup.get_picked_model(model_reference) is not None:
                picked_row_nodes.append(read_node)
                continue
            group_by_item_source_nodes.append(read_node)

            simple_metric_model_lookup = model_reference_to_simple_metric_model_lookup.get(model_reference)

            if simple_metric_model_lookup is None:
                # Dimension sources may not have any simple-metric inputs -> no aggregation time dimensions.
                source_nodes_for_metric_queries.append(read_node)
            else:
                # Splits the simple metrics by distinct aggregate time dimension.
                for (
                    time_dimension_name
                ) in simple_metric_model_lookup.aggregation_time_dimension_name_to_simple_metric_inputs.keys():
                    metric_time_transform_node = MetricTimeDimensionTransformNode.create(
                        parent_node=read_node,
                        aggregation_time_dimension_reference=TimeDimensionReference(time_dimension_name),
                    )
                    source_nodes_for_metric_queries.append(metric_time_transform_node)

        return SourceNodeSet(
            time_spine_metric_time_nodes=self._time_spine_metric_time_nodes,
            time_spine_read_nodes=self._time_spine_read_nodes,
            source_nodes_for_group_by_item_queries=tuple(group_by_item_source_nodes),
            source_nodes_for_metric_queries=tuple(source_nodes_for_metric_queries),
            picked_row_nodes=tuple(picked_row_nodes),
        )

    def build_source_node_inputs_for_group_by_metric(self, group_by_metric_spec: GroupByMetricSpec) -> EhatQuerySpec:
        """Build source node inputs used to satisfy requested group by metrics.

        Group by metrics are essentially metric subqueries that operate as source nodes in the DataflowPlanBuilder. We
        provide the inputs here because they require an entire DataFlowPlan generation step.

        This is just a wrapper around the query parser method, stored here to limit the scope of the DataFlowPlanBuilder's
        dependency on the query parser to only source nodes.
        """
        return self._query_parser.build_query_spec_for_group_by_metric_source_node(group_by_metric_spec)
