from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from ehat_semantics.model.semantics.linkable_element_set_base import AnnotatedSpec
from ehat_semantics.query.group_by_item.filter_spec_resolution.exists_resolver import ExistsResolver
from ehat_semantics.query.group_by_item.group_by_item_resolver import GroupByItemResolution, GroupByItemResolver
from ehat_semantics.query.group_by_item.resolution_dag.dag import GroupByItemResolutionDag
from ehat_semantics.query.group_by_item.resolution_path import EhatQueryResolutionPath
from ehat_semantics.query.issues.group_by_item_resolver.collection_issue import CollectionIssue
from ehat_semantics.query.issues.issues_base import EhatQueryResolutionIssueSet
from ehat_semantics.specs.each_group_by import EachGroupBy
from ehat_semantics.specs.entity_spec import EntitySpec
from ehat_semantics.specs.patterns.spec_pattern import SpecPattern

from ehat_semantic_interfaces.call_parameter_sets import EachCallParameterSet, InvalidExistsException

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EachResolution:
    """The result of resolving an `EACH(...)` in the group-by of a query."""

    # `None` if there are issues.
    each: Optional[EachGroupBy]
    # How the metrics get to the entity that has the rows, e.g. `order` for `EACH(order__tags.tag_name)`.
    entity_resolution: GroupByItemResolution
    # The entity that each simple metric uses. If it's the same for two names, those have the same rows.
    row_entities: Tuple[EntitySpec, ...]
    issue_set: EhatQueryResolutionIssueSet


class EachResolver:
    """Resolves `EACH(order__tags.tag_name)` in the group-by of a query."""

    def __init__(self, manifest_lookup: SemanticManifestLookup, resolution_dag: GroupByItemResolutionDag) -> None:
        """Initializer.

        Args:
            manifest_lookup: Lookup for the manifest.
            resolution_dag: The DAG for the query. The sink node is the one for the query.
        """
        self._manifest_lookup = manifest_lookup
        self._query_node = resolution_dag.sink_node
        self._metric_nodes = self._query_node.inclusive_ancestors().simple_metric_nodes
        self._exists_resolver = ExistsResolver(manifest_lookup.collection_lookup)

    def resolve(self, call: EachCallParameterSet, column_name: str, entity_pattern: SpecPattern) -> EachResolution:
        """Resolve the call. The pattern describes the entity that has the rows, e.g. `order`."""
        entity_resolution = self._resolve_entity(entity_pattern, GroupByItemResolutionDag(self._query_node))
        issue_set = EhatQueryResolutionIssueSet()
        each = None
        row_entities: Tuple[EntitySpec, ...] = ()
        try:
            entity = self._get_entity(entity_resolution)
            row_entities = tuple(
                self._exists_resolver.get_each_entity(metric_entity)
                for metric_entity in self._get_metric_entities(call, entity_pattern, entity)
            )
            if entity is None:
                issue_set = entity_resolution.issue_set
            else:
                each = self._exists_resolver.resolve_each(call, column_name, entity)
        except InvalidExistsException as e:
            issue_set = EhatQueryResolutionIssueSet.from_issue(
                CollectionIssue.create(
                    description=str(e),
                    query_resolution_path=EhatQueryResolutionPath.from_path_item(self._query_node),
                )
            )
        return EachResolution(
            each=each, entity_resolution=entity_resolution, row_entities=row_entities, issue_set=issue_set
        )

    def _get_metric_entities(
        self, call: EachCallParameterSet, entity_pattern: SpecPattern, entity: Optional[AnnotatedSpec]
    ) -> Sequence[AnnotatedSpec]:
        """Return the entity that each simple metric uses. Raise an exception if the groups have no meaning for a metric."""
        entity_name, path = call.rows.entity.entity_reference.element_name, call.rows.path
        if len(self._metric_nodes) == 0:
            normal_name = self._exists_resolver.get_normal_name(call, entity) if entity is not None else None
            raise InvalidExistsException(
                "EACH needs a metric." + (f" To list the values, group by `{normal_name}`." if normal_name else "")
            )
        metric_entities: List[AnnotatedSpec] = []
        for metric_node in self._metric_nodes:
            metric_name = metric_node.metric_reference.element_name
            # With the full name, the item is for the entity in the semantic model. e.g. `buyer` for `customer`.
            (full_name,) = self._manifest_lookup.metric_lookup.find_full_names(
                metric_node.metric_reference, entity_pattern.name_elements
            ).values()
            metric_resolution = self._resolve_entity(
                entity_pattern if full_name is None else entity_pattern.with_name_elements(full_name),
                GroupByItemResolutionDag(metric_node),
            )
            metric_entity = self._get_entity(metric_resolution)
            if metric_entity is None:
                if any(issue.candidate_paths for issue in metric_resolution.issue_set.issues):
                    # There are multiple paths to the entity. The issue for the query has the names to choose from.
                    return ()
                raise InvalidExistsException(
                    f"`{metric_name}` has no `{entity_name}`, so it can't be grouped by `{path}`."
                )
            # Otherwise, a tag would count under each of the tags of its order.
            if self._exists_resolver.has_one_row(call, metric_entity):
                raise InvalidExistsException(
                    f"`{metric_name}` already has one of `{path}` for each row. Group it by "
                    f"`{self._exists_resolver.get_normal_name(call, metric_entity)}`, in a separate query."
                )
            metric_entities.append(metric_entity)
        return metric_entities

    def _resolve_entity(self, entity_pattern: SpecPattern, dag: GroupByItemResolutionDag) -> GroupByItemResolution:
        return GroupByItemResolver(
            manifest_lookup=self._manifest_lookup, resolution_dag=dag
        ).resolve_matching_item_for_querying(spec_pattern=entity_pattern, suggestion_generator=None)

    @staticmethod
    def _get_entity(resolution: GroupByItemResolution) -> Optional[AnnotatedSpec]:
        if resolution.spec is None:
            return None
        (entity,) = resolution.linkable_element_set.annotated_specs
        return entity
