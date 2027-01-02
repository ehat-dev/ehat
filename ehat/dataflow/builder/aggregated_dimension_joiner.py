from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Dict, List, Tuple

from ehat_semantics.errors.error_classes import UnableToSatisfyQueryError
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from ehat_semantics.specs.instance_spec import LinkableInstanceSpec
from ehat_semantics.specs.linkable_spec_set import LinkableSpecSet

from ehat.dataflow.dataflow_plan import DataflowPlanNode
from ehat.dataflow.nodes.join_aggregated_dimensions import AggregatedDimensionJoin, JoinAggregatedDimensionsNode
from ehat.plan_conversion.to_sql_plan.dataflow_to_subquery import DataflowNodeToSqlSubqueryVisitor
from ehat_semantic_interfaces.protocols import Entity
from ehat_semantic_interfaces.references import EntityReference, SemanticModelElementReference, SemanticModelReference
from ehat_semantic_interfaces.type_enums import EntityType

logger = logging.getLogger(__name__)


class AggregatedDimensionJoiner:
    """Adds dimensions with an `aggregation` to the nodes that have the key of the entity, so that they can be used in joins.

    e.g. `is_gift` for each `order` is calculated from the tags. It's joined to the `order` of any table, such as items. No
    table with a row for each order is needed, and it doesn't matter if there is one.
    """

    def __init__(  # noqa: D107
        self,
        semantic_manifest_lookup: SemanticManifestLookup,
        node_data_set_resolver: DataflowNodeToSqlSubqueryVisitor,
    ) -> None:
        self._semantic_model_lookup = semantic_manifest_lookup.semantic_model_lookup
        self._aggregated_dimension_lookup = semantic_manifest_lookup.aggregated_dimension_lookup
        self._node_data_set_resolver = node_data_set_resolver

    def select_specs(self, linkable_specs: LinkableSpecSet) -> Tuple[LinkableInstanceSpec, ...]:
        """Return the specs of dimensions with an `aggregation`, e.g. `item__order__is_gift`."""
        return tuple(
            spec
            for spec in (*linkable_specs.dimension_specs, *linkable_specs.time_dimension_specs)
            if self._aggregated_dimension_lookup.find_for_spec(spec) is not None
        )

    def join_to_left_nodes(
        self, nodes: Sequence[DataflowPlanNode], specs: Sequence[LinkableInstanceSpec]
    ) -> Sequence[DataflowPlanNode]:
        """Add the dimensions of entities in the same row, e.g. `order__is_gift` to items."""
        return tuple(self._join(node, tuple(spec for spec in specs if len(spec.entity_links) == 1)) for node in nodes)

    def join_to_right_nodes(
        self, nodes: Sequence[DataflowPlanNode], specs: Sequence[LinkableInstanceSpec]
    ) -> Sequence[DataflowPlanNode]:
        """Add the dimensions that need another table first, e.g. `order__customer__first_order_at` to orders."""
        return tuple(
            self._join(
                node,
                tuple(
                    spec
                    for spec in specs
                    if len(spec.entity_links) == 2 and self._can_be_joined_on(node, spec.entity_links[0])
                ),
            )
            for node in nodes
        )

    def join_to_primary_nodes(
        self, nodes: Sequence[DataflowPlanNode], specs: Sequence[LinkableInstanceSpec]
    ) -> Sequence[DataflowPlanNode]:
        """Add the dimensions to the table that has a row for each entity, e.g. `order__is_gift` to orders.

        This is for queries without a metric. With one, its rows are the ones that get the values. Otherwise, it's not known which
        orders to use if there isn't exactly one table for them, so that's an error.
        """
        node_to_specs: Dict[DataflowPlanNode, List[LinkableInstanceSpec]] = {node: [] for node in nodes}
        for spec in specs:
            if len(spec.entity_links) != 1:
                continue
            entity_reference = spec.entity_links[0]
            primary_nodes: List[DataflowPlanNode] = []
            model_names: List[str] = []
            for node in nodes:
                for model_reference, entity in self._get_entities(node):
                    if entity.type is EntityType.PRIMARY and entity.reference == entity_reference:
                        primary_nodes.append(node)
                        model_names.append(model_reference.semantic_model_name)
            if len(primary_nodes) != 1:
                entity_name = entity_reference.element_name
                found = (
                    "there are several: " + ", ".join(f"`{name}`" for name in sorted(model_names))
                    if model_names
                    else "there is none"
                )
                raise UnableToSatisfyQueryError(
                    f"`{entity_name}__{spec.element_name}` is calculated for each `{entity_name}`. Without a metric, this needs "
                    f"exactly one semantic model with `{entity_name}` as the primary entity, to know which ones to list, but "
                    f"{found}. Add a metric to the query."
                )
            node_to_specs[primary_nodes[0]].append(spec)
        return tuple(self._join(node, node_specs) for node, node_specs in node_to_specs.items())

    def create_no_join_error(self, specs: Sequence[LinkableInstanceSpec]) -> UnableToSatisfyQueryError:
        """The error for a query without a metric, if there's no way to get everything."""
        descriptions = []
        for spec in specs:
            aggregated_dimension = self._aggregated_dimension_lookup.find_for_spec(spec)
            assert aggregated_dimension is not None, f"{spec} isn't for a dimension with an aggregation"
            name = "__".join((*(link.element_name for link in spec.entity_links), spec.element_name))
            descriptions.append(f"`{name}` (calculated from `{aggregated_dimension.semantic_model.name}`)")
        return UnableToSatisfyQueryError(
            f"There is no way to get {', '.join(dict.fromkeys(descriptions))} together with the rest of the query without a "
            f"metric. Add a metric to the query."
        )

    def _join(self, node: DataflowPlanNode, specs: Sequence[LinkableInstanceSpec]) -> DataflowPlanNode:
        entity_references = {entity.reference for _, entity in self._get_entities(node)} if specs else set()
        joins: Dict[AggregatedDimensionJoin, None] = {}
        for spec in specs:
            aggregated_dimension = self._aggregated_dimension_lookup.find_for_spec(spec)
            if aggregated_dimension is not None and spec.entity_links[-1] in entity_references:
                element_reference = SemanticModelElementReference(
                    aggregated_dimension.semantic_model.name, aggregated_dimension.dimension.name
                )
                joins[AggregatedDimensionJoin(spec.entity_links[-1], element_reference)] = None
        return JoinAggregatedDimensionsNode.create(node, tuple(joins)) if joins else node

    def _can_be_joined_on(self, node: DataflowPlanNode, entity_reference: EntityReference) -> bool:
        joined_references = self._semantic_model_lookup.get_joined_entity_references(entity_reference)
        return any(
            entity.type is not EntityType.FOREIGN and entity.reference in joined_references
            for _, entity in self._get_entities(node)
        )

    def _get_entities(self, node: DataflowPlanNode) -> Sequence[Tuple[SemanticModelReference, Entity]]:
        """Return the entities of the table in the node, and not those of tables that were joined to it."""
        entities = []
        for instance in self._node_data_set_resolver.get_output_data_set(node).instance_set.entity_instances:
            if len(instance.spec.entity_links) > 0:
                continue
            (element,) = instance.defined_from
            entity = self._semantic_model_lookup.get_entity_in_semantic_model(element)
            assert entity is not None, f"{element} isn't in the semantic manifest"
            entities.append((element.semantic_model_reference, entity))
        return entities
