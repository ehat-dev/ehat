from __future__ import annotations

import logging

from ehat_semantics.semantic_graph.attribute_resolution.attribute_recipe_step import (
    AttributeRecipeStep,
)
from ehat_semantics.semantic_graph.builder.subgraph_generator import (
    SemanticSubgraphGenerator,
)
from ehat_semantics.semantic_graph.edges.sg_edges import (
    EntityAttributeEdge,
    EntityRelationshipEdge,
    JoinToModelEdge,
)
from ehat_semantics.semantic_graph.model_id import SemanticModelId
from ehat_semantics.semantic_graph.nodes.attribute_nodes import CategoricalDimensionAttributeNode
from ehat_semantics.semantic_graph.nodes.entity_nodes import (
    AggregatedRowsNode,
    JoinedModelNode,
    LocalModelNode,
    TimeDimensionNode,
    TimeNode,
)
from ehat_semantics.semantic_graph.sg_interfaces import SemanticGraphEdge
from typing_extensions import override

from ehat_semantic_interfaces.aggregated_dimensions import AggregatedDimension, find_aggregated_dimensions
from ehat_semantic_interfaces.enum_extension import assert_values_exhausted
from ehat_semantic_interfaces.type_enums import DimensionType

logger = logging.getLogger(__name__)


class AggregatedDimensionSubgraphGenerator(SemanticSubgraphGenerator):
    """Generator that adds edges for dimensions that are calculated from many rows, e.g. `is_gift` from the tags of an order.

    Every semantic model that has the key of an order leads to them, so this doesn't need one for the orders:

        LocalModel(items) -> AggregatedRows(tags.order) -> CategoricalDimension(is_gift)
    """

    @override
    def add_edges_for_manifest(self, edge_list: list[SemanticGraphEdge]) -> None:
        for aggregated_dimension in find_aggregated_dimensions(self._manifest_object_lookup.semantic_models):
            for lookup in self._manifest_object_lookup.model_object_lookups:
                model_id = SemanticModelId.get_instance(lookup.semantic_model.name)
                for entity in lookup.semantic_model.entities:
                    if entity.name == aggregated_dimension.entity_name:
                        self._add_edges(aggregated_dimension, model_id, entity.reference.element_name, edge_list)

    def _add_edges(
        self,
        aggregated_dimension: AggregatedDimension,
        left_model_id: SemanticModelId,
        entity_link_name: str,
        edge_list: list[SemanticGraphEdge],
    ) -> None:
        """Add the edges for a semantic model that has the entity. The name of the entity there can be a role."""
        rows_model_id = SemanticModelId.get_instance(aggregated_dimension.semantic_model.name)
        rows_node = AggregatedRowsNode.get_instance(entity_name=entity_link_name, model_id=rows_model_id)
        for left_node in (LocalModelNode.get_instance(left_model_id), JoinedModelNode.get_instance(left_model_id)):
            edge_list.append(
                JoinToModelEdge.create(
                    tail_node=left_node,
                    head_node=rows_node,
                    right_model_id=rows_model_id,
                    # As with a role, it's not the same row if it's the same semantic model. e.g. for an order, the date of
                    # the customer's first order.
                    joined_by_role=True,
                )
            )
        dimension = aggregated_dimension.dimension
        if dimension.type is DimensionType.CATEGORICAL:
            edge_list.append(
                EntityAttributeEdge.create(
                    tail_node=rows_node, head_node=CategoricalDimensionAttributeNode.get_instance(dimension.name)
                )
            )
        elif dimension.type is DimensionType.TIME:
            time_dimension_node = TimeDimensionNode.get_instance(dimension.name)
            model_lookup = self._manifest_object_lookup.model_id_to_lookup[rows_model_id]
            edge_list.append(
                EntityRelationshipEdge.create(
                    tail_node=rows_node,
                    head_node=time_dimension_node,
                    recipe_update=AttributeRecipeStep(
                        set_source_time_grain=model_lookup.time_dimension_name_to_grain[dimension.name]
                    ),
                )
            )
            edge_list.append(
                EntityRelationshipEdge.create(tail_node=time_dimension_node, head_node=TimeNode.get_instance())
            )
        else:
            assert_values_exhausted(dimension.type)
