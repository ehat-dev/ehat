from __future__ import annotations

import logging
import unicodedata
from typing import TYPE_CHECKING, Iterable, Sequence

from metricflow_semantics.model.linkable_element_property import GroupByItemProperty
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from metricflow_semantics.model.semantics.metric_lookup import MetricLookup
from metricflow_semantics.query.group_by_item.filter_spec_resolution.filter_spec_lookup import (
    FilterSpecResolutionLookUp,
)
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
    ) -> None:
        """Include columns referenced only by filters when checking the resolved query."""
        super().__init__(manifest_lookup, resolver_input_for_query, resolve_group_by_item_result, resolve_metric_result)
        self._filter_spec_lookup = filter_spec_lookup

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
            if any(dim.name == name and not dim.expr for dim in model.dimensions) or any(
                entity.name == name and not entity.expr for entity in model.entities
            ):
                return True
        return False

    @override
    def validate_simple_metric_in_resolution_dag(
        self, metric_reference: MetricReference, resolution_path: MetricFlowQueryResolutionPath
    ) -> MetricFlowQueryResolutionIssueSet:
        lookup = self._manifest_lookup.manifest_object_lookup
        metric_input = lookup.simple_metric_name_to_input[metric_reference.element_name]
        names = []
        if self._uses_implicit_column(metric_input.agg_time_dimension_name, (metric_input.model_id,)):
            names.append(metric_input.agg_time_dimension_name)
        window = metric_input.non_additive_dimension
        if window is not None:
            names.extend(window.window_groupings)
            if self._uses_implicit_column(window.name, (metric_input.model_id,)):
                names.append(window.name)
        return self._validate_names(names, resolution_path)

    @override
    def validate_complex_metric_in_resolution_dag(
        self, metric_reference: MetricReference, resolution_path: MetricFlowQueryResolutionPath
    ) -> MetricFlowQueryResolutionIssueSet:
        metric = self._manifest_lookup.metric_lookup.get_metric(metric_reference)
        inputs = MetricLookup.metric_inputs(metric, include_conversion_metric_input=True)
        # Input columns can be referenced both before and after aliasing.
        names = [name for item in inputs for name in (item.name, item.alias)]
        conversion = metric.type_params.conversion_type_params
        if conversion is not None:
            names.append(conversion.entity)
            for pair in conversion.constant_properties or ():
                names.extend((pair.base_property, pair.conversion_property))
        return self._validate_names(names, resolution_path)

    @override
    def validate_query_in_resolution_dag(
        self,
        metrics_in_query: Sequence[MetricReference],
        where_filter_intersection: WhereFilterIntersection,
        resolution_path: MetricFlowQueryResolutionPath,
    ) -> MetricFlowQueryResolutionIssueSet:
        group_by_result = self._resolve_group_by_item_result
        names = [ref.element_name for ref in metrics_in_query]
        for spec in self._resolve_metric_result.metric_specs + group_by_result.group_by_item_specs:
            if spec.alias is not None:
                names.append(spec.alias)

        items = list(group_by_result.linkable_element_set.annotated_specs)
        for resolution in self._filter_spec_lookup.spec_resolutions:
            items.extend(resolution.resolved_group_by_item_set.annotated_specs)
        # Distinct-values queries resolve each model locally, even when the plan must join them.
        distinct_join = not metrics_in_query and len({model for item in items for model in item.origin_model_ids}) > 1
        for item in items:
            names.append(item.spec.dunder_name)
            if GroupByItemProperty.METRIC in item.element_properties:
                names.append(item.element_name)
                names.extend(item.metric_subquery_entity_link_names)
            elif self._uses_implicit_column(item.element_name, item.origin_model_ids):
                names.append(item.element_name)
            # A joined listing__true is selected as true before the join. A local listing__true stays qualified.
            if distinct_join or GroupByItemProperty.JOINED in item.element_properties:
                names.append(item.spec.without_entity_links.dunder_name)
                names.extend(item.entity_link_names)
        return self._validate_names(names, resolution_path)
