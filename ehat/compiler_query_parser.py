from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from typing import Optional

from ehat_semantics.model.linkable_element_property import GroupByItemProperty
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from ehat_semantics.model.semantics.element_filter import GroupByItemSetFilter
from ehat_semantics.naming.object_builder_scheme import ObjectBuilderNamingScheme
from ehat_semantics.query.group_by_item.filter_spec_resolution.filter_spec_resolver import with_full_name
from ehat_semantics.query.other_paths import OtherPathFinder
from ehat_semantics.query.query_parser import EhatQueryParser, ParseQueryResult
from ehat_semantics.query.query_resolution import InputToIssueSetMapping
from ehat_semantics.specs.group_by_metric_spec import GroupByMetricSpec
from ehat_semantics.specs.instance_spec import InstanceSpec
from ehat_semantics.specs.linkable_spec_set import LinkableSpecSet
from ehat_semantics.specs.order_by_spec import OrderBySpec
from ehat_semantics.specs.patterns.typed_patterns import GroupByMetricPattern
from ehat_semantics.specs.query_spec import EhatQuerySpec
from typing_extensions import override

from ehat.compiler_errors import error_for_issues, join_path_names, literal_free_errors
from ehat.compiler_models import EhatQueryError
from ehat_semantic_interfaces.call_parameter_sets import JinjaCallParameterSets, MetricCallParameterSet
from ehat_semantic_interfaces.parsing.where_filter.jinja_object_parser import JinjaObjectParser, QueryItemLocation

logger = logging.getLogger(__name__)


class CompilerQueryParser(EhatQueryParser):
    """Parses queries for `EhatCompiler`.

    Compared to the base class, this raises `EhatQueryError`, allows `Metric('bookings', group_by=['listing'])` as a
    group-by item, and rejects private metrics in the query.
    """

    def __init__(self, semantic_manifest_lookup: SemanticManifestLookup) -> None:  # noqa: D107
        super().__init__(semantic_manifest_lookup)
        self._private_metric_names = frozenset(
            metric.name.lower()
            for metric in semantic_manifest_lookup.semantic_manifest.metrics
            if metric.type_params.is_private
        )

    @override
    def _raise_exception_if_there_are_errors(self, input_to_issue_set: InputToIssueSetMapping) -> None:
        error = error_for_issues(input_to_issue_set, self._private_metric_names)
        if error is not None:
            raise error

    @literal_free_errors
    def parse(
        self,
        metrics: Sequence[str],
        group_by: Sequence[str] = (),
        where: Sequence[str] = (),
        saved_filters: Sequence[str] = (),
        order_by: Sequence[str] = (),
        limit: Optional[int] = None,
        time_constraint_start: Optional[datetime] = None,
        time_constraint_end: Optional[datetime] = None,
    ) -> ParseQueryResult:
        """Resolve a query. Filters from the manifest go in `saved_filters`, as those can use private metrics."""
        for sql_template in where:
            for metric_call in self._parse_calls(sql_template).metric_call_parameter_sets:
                self._check_is_public(metric_call.metric_reference.element_name)

        # The base class does not resolve metrics in the group-by items. Leave them out, and add them to its result.
        metric_items = {index: call for index, item in enumerate(group_by) if (call := self._metric_call(item))}
        metric_orders = {
            index: call
            for index, item in enumerate(order_by)
            if (call := self._metric_call(item, QueryItemLocation.ORDER_BY))
        }
        parse_result = self.parse_and_validate_query(
            metric_names=metrics,
            group_by_names=[item for index, item in enumerate(group_by) if index not in metric_items],
            where_constraint_strs=(*saved_filters, *where),
            order_by_names=[item for index, item in enumerate(order_by) if index not in metric_orders],
            limit=limit,
            time_constraint_start=time_constraint_start,
            time_constraint_end=time_constraint_end,
        )
        query_spec = parse_result.query_spec
        for queried_metric_spec in query_spec.metric_specs:
            self._check_is_public(queried_metric_spec.element_name)
        if not metric_items and not metric_orders:
            return parse_result

        metric_specs = {index: self._resolve_metric_item(call, query_spec) for index, call in metric_items.items()}
        if len(set(metric_specs.values())) < len(metric_specs):
            raise EhatQueryError("INVALID_QUERY")
        # Insert the items in ascending order, so that each ends up at its original position.
        item_specs: list[InstanceSpec] = list(query_spec.input_spec_order.group_by_item_specs)
        for index, metric_spec in metric_specs.items():
            item_specs.insert(index, metric_spec)
        order_by_specs = list(query_spec.order_by_specs)
        for index, call in metric_orders.items():
            metric_spec = self._resolve_metric_item(call, query_spec)
            if metric_spec not in metric_specs.values():
                raise EhatQueryError("INVALID_QUERY", metric_spec.element_name)
            order_by_specs.insert(index, OrderBySpec(instance_spec=metric_spec, descending=bool(call.descending)))
        other_path_finder = OtherPathFinder(self._manifest_lookup)
        for call in (*metric_items.values(), *metric_orders.values()):
            other_path_finder.add_metric_call(
                [queried_metric_spec.reference for queried_metric_spec in query_spec.metric_specs], call
            )
        return replace(
            parse_result,
            other_paths=(*parse_result.other_paths, *other_path_finder.other_paths),
            query_spec=replace(
                query_spec,
                group_by_metric_specs=tuple(metric_specs.values()),
                order_by_specs=tuple(order_by_specs),
                input_spec_order=replace(query_spec.input_spec_order, group_by_item_specs=tuple(item_specs)),
            ),
        )

    def _check_is_public(self, metric_name: str) -> None:
        if metric_name.lower() in self._private_metric_names:
            raise EhatQueryError("PRIVATE_METRIC", metric_name)

    def _parse_calls(
        self, sql_template: str, location: QueryItemLocation = QueryItemLocation.NON_ORDER_BY
    ) -> JinjaCallParameterSets:
        return JinjaObjectParser.parse_call_parameter_sets(
            sql_template,
            custom_granularity_names=self._manifest_lookup.semantic_model_lookup.custom_granularity_names,
            query_item_location=location,
        )

    def _metric_call(
        self, item: str, location: QueryItemLocation = QueryItemLocation.NON_ORDER_BY
    ) -> Optional[MetricCallParameterSet]:
        """Parse an item like `Metric('bookings', group_by=['listing'])`. Returns None for other items."""
        if not ObjectBuilderNamingScheme().input_str_follows_scheme(item, self._manifest_lookup, location):
            return None
        calls = self._parse_calls("{{ " + item + " }}", location).metric_call_parameter_sets
        return calls[0] if calls and calls[0].group_by else None

    def _resolve_metric_item(self, call: MetricCallParameterSet, query_spec: EhatQuerySpec) -> GroupByMetricSpec:
        name = call.metric_reference.element_name
        self._check_is_public(name)
        if not query_spec.metric_specs:
            raise EhatQueryError("INVALID_QUERY", name)
        queried_metric_references = [metric_spec.reference for metric_spec in query_spec.metric_specs]
        available_items = self._manifest_lookup.metric_lookup.get_common_group_by_items(
            metric_references=queried_metric_references,
            set_filter=GroupByItemSetFilter.create(any_properties_allowlist=(GroupByItemProperty.METRIC,)),
        )
        pattern = GroupByMetricPattern.from_call_parameter_set(
            with_full_name(self._manifest_lookup, queried_metric_references, call)
        )
        matches = LinkableSpecSet.create_from_specs(pattern.match(available_items.specs)).group_by_metric_specs
        if not matches:
            candidates = pattern.match_any_meaning(
                available_items.specs, self._manifest_lookup.semantic_model_lookup.entity_name_to_roles
            )
            if candidates:
                raise EhatQueryError("AMBIGUOUS_JOIN_PATH", name, competing_paths=join_path_names(candidates))
            raise EhatQueryError("INVALID_DIMENSION", name)
        if len(matches) > 1:
            raise EhatQueryError("AMBIGUOUS_JOIN_PATH", name, competing_paths=[spec.dunder_name for spec in matches])
        return matches[0]
