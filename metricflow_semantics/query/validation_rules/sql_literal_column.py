from __future__ import annotations

import logging
import unicodedata
from typing import TYPE_CHECKING, Callable, Iterable, Sequence

from metricflow_semantics.model.linkable_element_property import GroupByItemProperty
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from metricflow_semantics.model.semantics.linkable_element_set_base import AnnotatedSpec
from metricflow_semantics.model.semantics.metric_lookup import MetricLookup
from metricflow_semantics.query.group_by_item.filter_spec_resolution.filter_spec_lookup import (
    FilterSpecResolutionLookUp,
)
from metricflow_semantics.query.group_by_item.resolution_dag.dag import GroupByItemResolutionDag
from metricflow_semantics.query.group_by_item.resolution_dag.dag_builder import GroupByItemResolutionDagBuilder
from metricflow_semantics.query.group_by_item.resolution_path import MetricFlowQueryResolutionPath
from metricflow_semantics.query.issues.issues_base import MetricFlowQueryIssueType, MetricFlowQueryResolutionIssueSet
from metricflow_semantics.query.issues.parsing.sql_literal_column import SqlLiteralColumnIssue
from metricflow_semantics.query.resolver_inputs.query_resolver_inputs import ResolverInputForQuery
from metricflow_semantics.query.validation_rules.base_validation_rule import PostResolutionQueryValidationRule
from metricflow_semantics.semantic_graph.model_id import SemanticModelId
from typing_extensions import override

from metricflow_semantic_interfaces.protocols import WhereFilterIntersection
from metricflow_semantic_interfaces.references import MetricReference

if TYPE_CHECKING:
    from metricflow_semantics.query.query_resolver import ResolveGroupByItemsResult, ResolveMetricsResult

logger = logging.getLogger(__name__)


def _is_sql_literal(name: str) -> bool:
    # Some engines ignore invisible formatting at token boundaries, e.g. DuckDB reads "true\u200b" as TRUE.
    if not name.isascii():
        padding = "".join(char for char in name if char.isspace() or unicodedata.category(char) == "Cf")
        name = name.strip(padding)
    # Only ASCII letters form keywords. Unicode case folding would turn the long s in "falſe" into an s.
    return name.isascii() and name.strip().lower() in ("true", "false", "null")


class SqlLiteralColumnValidationRule(PostResolutionQueryValidationRule):
    """Reject names that become literal values when SQL refers to a column without a table qualifier."""

    def __init__(
        self,
        manifest_lookup: SemanticManifestLookup,
        resolver_input_for_query: ResolverInputForQuery,
        resolve_group_by_item_result: ResolveGroupByItemsResult,
        resolve_metric_result: ResolveMetricsResult,
        filter_spec_lookup: FilterSpecResolutionLookUp,
        build_filter_spec_lookup: Callable[[GroupByItemResolutionDag], FilterSpecResolutionLookUp],
    ) -> None:
        """Include columns referenced only by filters when checking the resolved query."""
        super().__init__(manifest_lookup, resolver_input_for_query, resolve_group_by_item_result, resolve_metric_result)
        self._filter_spec_lookup = filter_spec_lookup
        self._build_filter_spec_lookup = build_filter_spec_lookup

    @staticmethod
    def _validate_names(
        names: Iterable[str | None], resolution_path: MetricFlowQueryResolutionPath
    ) -> MetricFlowQueryResolutionIssueSet:
        return MetricFlowQueryResolutionIssueSet(
            issues=tuple(
                SqlLiteralColumnIssue(
                    issue_type=MetricFlowQueryIssueType.ERROR,
                    parent_issues=(),
                    query_resolution_path=resolution_path,
                    column_name=name,
                )
                for name in dict.fromkeys(names)
                if name is not None and _is_sql_literal(name)
            )
        )

    def _uses_implicit_column(self, name: str, model_ids: Iterable[SemanticModelId]) -> bool:
        """Without an expression, even a qualified output may read a bare physical column."""
        if not _is_sql_literal(name):
            return False
        for model_id in model_ids:
            model = self._manifest_lookup.manifest_object_lookup.model_id_to_lookup[model_id].semantic_model
            if (
                any(dim.name == name and not dim.expr for dim in model.dimensions)
                or any(entity.name == name and not entity.expr for entity in model.entities)
                or any(measure.name == name and not measure.expr for measure in model.measures)
            ):
                return True
        return False

    def _simple_metric_names(self, metric_name: str) -> Iterable[str]:
        lookup = self._manifest_lookup.manifest_object_lookup
        metric_input = lookup.simple_metric_name_to_input[metric_name]
        columns = [metric_input.agg_time_dimension_name]
        # Proxy metrics fall back to the physical measure name when the measure has no expression.
        measure = lookup.get_metric(metric_name).type_params.measure
        if measure is not None and metric_input.expr == measure.name:
            columns.append(measure.name)
        window = metric_input.non_additive_dimension
        if window is not None:
            yield from window.window_groupings
            columns.append(window.name)
        for column in columns:
            if self._uses_implicit_column(column, (metric_input.model_id,)):
                yield column

    def _complex_metric_names(self, metric_reference: MetricReference) -> Iterable[str | None]:
        metric = self._manifest_lookup.metric_lookup.get_metric(metric_reference)
        inputs = MetricLookup.metric_inputs(metric, include_conversion_metric_input=True)
        # Input columns can be referenced both before and after aliasing.
        for item in inputs:
            yield item.name
            yield item.alias
        conversion = metric.type_params.conversion_type_params
        if conversion is not None:
            yield conversion.entity
            for pair in conversion.constant_properties or ():
                yield pair.base_property
                yield pair.conversion_property
            # The resolution DAG follows only the base side of a conversion.
            if conversion.conversion_metric is not None:
                yield from self._simple_metric_names(conversion.conversion_metric.name)

    @override
    def validate_simple_metric_in_resolution_dag(
        self, metric_reference: MetricReference, resolution_path: MetricFlowQueryResolutionPath
    ) -> MetricFlowQueryResolutionIssueSet:
        return self._validate_names(self._simple_metric_names(metric_reference.element_name), resolution_path)

    @override
    def validate_complex_metric_in_resolution_dag(
        self, metric_reference: MetricReference, resolution_path: MetricFlowQueryResolutionPath
    ) -> MetricFlowQueryResolutionIssueSet:
        return self._validate_names(self._complex_metric_names(metric_reference), resolution_path)

    @override
    def validate_query_in_resolution_dag(
        self,
        metrics_in_query: Sequence[MetricReference],
        where_filter_intersection: WhereFilterIntersection,
        resolution_path: MetricFlowQueryResolutionPath,
    ) -> MetricFlowQueryResolutionIssueSet:
        group_by_result = self._resolve_group_by_item_result
        names: list[str | None] = [ref.element_name for ref in metrics_in_query]
        names.extend(
            spec.alias for spec in self._resolve_metric_result.metric_specs + group_by_result.group_by_item_specs
        )

        items = list(group_by_result.linkable_element_set.annotated_specs)
        for resolution in self._filter_spec_lookup.spec_resolutions:
            items.extend(resolution.resolved_group_by_item_set.annotated_specs)
        # A shared entity can have several origins. A join is necessary only without a common source.
        distinct_join = False
        if not metrics_in_query:
            origins = [set(item.origin_model_ids) for item in items if item.origin_model_ids]
            distinct_join = bool(origins) and not set.intersection(*origins)
        names.extend(self._item_names(items, set(metrics_in_query), distinct_join))
        return self._validate_names(names, resolution_path)

    def _item_names(
        self,
        items: Sequence[AnnotatedSpec],
        checked_metrics: set[MetricReference],
        distinct_join: bool = False,
    ) -> Iterable[str | None]:
        subqueries = []
        for item in items:
            yield item.spec.dunder_name
            if GroupByItemProperty.METRIC in item.element_properties:
                yield item.element_name
                yield from item.metric_subquery_entity_link_names
                reference = MetricReference(item.element_name)
                if reference not in checked_metrics:
                    checked_metrics.add(reference)
                    subqueries.append(reference)
            elif self._uses_implicit_column(item.element_name, item.origin_model_ids):
                yield item.element_name

            # A joined listing__true is selected as true before the join. A local booking__true stays qualified.
            joined = GroupByItemProperty.JOINED in item.element_properties
            if distinct_join and not joined and item.entity_link_names:
                # Distinct items resolve locally. Only a shared entity can be used to join to this item.
                sources = self._manifest_lookup.manifest_object_lookup.entity_name_to_model_ids
                joined = any(
                    source not in item.origin_model_ids for source in sources.get(item.entity_link_names[-1], ())
                )
            if joined:
                yield item.spec.without_entity_links.dunder_name
                yield from item.entity_link_names

        if not subqueries:
            return
        # Group-by metrics are separate queries. Reuse resolution to include their inputs and metric-level filters.
        dag = GroupByItemResolutionDagBuilder(self._manifest_lookup).build(subqueries, where_filter_intersection=None)
        nodes = dag.sink_node.inclusive_ancestors()
        for simple_node in nodes.simple_metric_nodes:
            yield from self._simple_metric_names(simple_node.metric_reference.element_name)
        for complex_node in nodes.complex_metric_nodes:
            yield from self._complex_metric_names(complex_node.metric_reference)
        for resolution in self._build_filter_spec_lookup(dag).spec_resolutions:
            yield from self._item_names(resolution.resolved_group_by_item_set.annotated_specs, checked_metrics)
