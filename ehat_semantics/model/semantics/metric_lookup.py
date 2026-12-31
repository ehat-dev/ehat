from __future__ import annotations

import logging
from functools import cached_property
from typing import Dict, Final, Iterable, Mapping, Sequence

from ehat_semantics.errors.error_classes import (
    DuplicateMetricError,
    EhatInternalError,
    InvalidManifestException,
    MetricNotFoundError,
    UnknownMetricError,
)
from ehat_semantics.model.linkable_element_property import GroupByItemProperty
from ehat_semantics.model.semantics.element_filter import GroupByItemSetFilter
from ehat_semantics.model.semantics.linkable_element_set_base import BaseGroupByItemSet
from ehat_semantics.model.semantics.linkable_spec_resolver import (
    GroupByItemSetResolver,
)
from ehat_semantics.model.semantics.simple_metric_input import SimpleMetricInput
from ehat_semantics.semantic_graph.attribute_resolution.group_by_item_set import (
    GroupByItemSet,
)
from ehat_semantics.semantic_graph.lookups.manifest_object_lookup import ManifestObjectLookup
from ehat_semantics.specs.spec_set import group_specs_by_type
from ehat_semantics.specs.time_dimension_spec import TimeDimensionSpec
from ehat_semantics.toolkit.cache.result_cache import ResultCache
from ehat_semantics.toolkit.collections.ordered_set import FrozenOrderedSet, MutableOrderedSet, OrderedSet
from ehat_semantics.toolkit.ehat_logging.lazy_formattable import LazyFormat

from ehat_semantic_interfaces.enum_extension import assert_values_exhausted
from ehat_semantic_interfaces.naming.keywords import METRIC_TIME_ELEMENT_NAME
from ehat_semantic_interfaces.protocols import MetricInput
from ehat_semantic_interfaces.protocols.metric import Metric, MetricType
from ehat_semantic_interfaces.protocols.semantic_manifest import SemanticManifest
from ehat_semantic_interfaces.references import MetricReference, SemanticModelReference
from ehat_semantic_interfaces.type_enums.time_granularity import TimeGranularity
from ehat_semantic_interfaces.validations.metrics import RatioMetricRule

logger = logging.getLogger(__name__)


DEFAULT_COMMON_SET_FILTER: Final[GroupByItemSetFilter] = GroupByItemSetFilter.create(
    any_properties_denylist=(GroupByItemProperty.METRIC,)
)


class MetricLookup:
    """Tracks semantic information for metrics by linking them to semantic models."""

    def __init__(
        self,
        semantic_manifest: SemanticManifest,
        group_by_item_set_resolver: GroupByItemSetResolver,
        manifest_object_lookup: ManifestObjectLookup,
    ) -> None:
        """Initializer.

        Args:
            semantic_manifest: used to fetch and load the metrics and initialize the linkable spec resolver
        """
        self._metrics: Dict[MetricReference, Metric] = {}
        self._manifest_object_lookup = manifest_object_lookup

        for metric in semantic_manifest.metrics:
            alias_error = RatioMetricRule.input_alias_error(metric)
            if alias_error is not None:
                raise InvalidManifestException(alias_error.message)
            metric_reference = MetricReference(element_name=metric.name)
            if metric_reference in self._metrics:
                raise DuplicateMetricError(
                    LazyFormat(
                        "A duplicate metric was found in the manifest",
                        conflicting_metrics=[self._metrics[metric_reference], metric],
                    )
                )
            self._metrics[metric_reference] = metric

        self._group_by_item_set_resolver = group_by_item_set_resolver

        self._result_cache_for_get_min_queryable_time_granularity: ResultCache[
            MetricReference, TimeGranularity
        ] = ResultCache()
        self._result_cache_for_aggregation_time_dimension_specs: ResultCache[
            MetricReference, FrozenOrderedSet[TimeDimensionSpec]
        ] = ResultCache()
        self._result_cache_for_derived_from_semantic_models: ResultCache[
            MetricReference, FrozenOrderedSet[SemanticModelReference]
        ] = ResultCache()

    def get_group_by_items_for_distinct_values_query(
        self, set_filter: GroupByItemSetFilter = GroupByItemSetFilter.create()
    ) -> BaseGroupByItemSet:
        """Return the reachable linkable elements for a dimension values query with no metrics."""
        return self._group_by_item_set_resolver.get_set_for_distinct_values_query(set_filter)

    def get_derived_from_semantic_models(self, metric_reference: MetricReference) -> OrderedSet[SemanticModelReference]:
        """Return the semantic models that the given metric is derived from.

        i.e. the set of semantic models where constituent simple metrics are located.
        """
        result_cache = self._result_cache_for_derived_from_semantic_models
        result = result_cache.get(metric_reference)
        if result:
            return result.value

        metric = self.get_metric(metric_reference)
        metric_inputs = MetricLookup.metric_inputs(metric, include_conversion_metric_input=True)

        model_references: MutableOrderedSet[SemanticModelReference] = MutableOrderedSet()
        if len(metric_inputs) == 0:
            metric_aggregation_params = metric.type_params.metric_aggregation_params
            if metric_aggregation_params is None:
                raise EhatInternalError(LazyFormat("Expected `metric_aggregation_params` to be set", metric=metric))
            model_references.add(SemanticModelReference(metric_aggregation_params.semantic_model))
        else:
            model_references.update(
                *(
                    self.get_derived_from_semantic_models(MetricReference(metric_input.name))
                    for metric_input in metric_inputs
                )
            )

        return self._result_cache_for_derived_from_semantic_models.set_and_get(
            metric_reference, model_references.as_frozen()
        )

    def get_common_group_by_items(
        self,
        metric_references: Iterable[MetricReference] = (),
        set_filter: GroupByItemSetFilter = DEFAULT_COMMON_SET_FILTER,
        joins_disallowed: bool = False,
    ) -> BaseGroupByItemSet:
        """Gets the set of the valid group-by items common to all inputs.

        Only references to simple metrics can have a time dimension.
        """
        # If the filter specifies element names, make the call to the resolver without element names to get better
        # cache hit rates.
        element_name_allowlist = set_filter.element_name_allowlist
        resolver_filter = set_filter if element_name_allowlist is None else set_filter.without_element_name_allowlist()

        metric_references = tuple(metric_references)
        references_with_time_dimension = tuple(
            reference for reference in metric_references if reference.time_dimension is not None
        )
        other_references = tuple(reference for reference in metric_references if reference.time_dimension is None)

        # The available `metric_time` items depend on the grain of the time dimension, so resolve those one by one.
        item_sets = [
            self._group_by_item_set_resolver.get_common_set(
                metric_references=(reference,),
                set_filter=resolver_filter,
                joins_disallowed=joins_disallowed,
                metric_time_grain=self.get_simple_metric_input(reference).agg_time_dimension_grain,
            )
            for reference in references_with_time_dimension
        ]
        if other_references or not references_with_time_dimension:
            item_sets.append(
                self._group_by_item_set_resolver.get_common_set(
                    metric_references=other_references,
                    set_filter=resolver_filter,
                    joins_disallowed=joins_disallowed,
                )
            )
        result_superset = item_sets[0].intersection(*item_sets[1:])
        if element_name_allowlist is None:
            return result_superset

        return GroupByItemSet(
            annotated_specs=tuple(
                annotated_spec
                for annotated_spec in result_superset.annotated_specs
                if annotated_spec.element_name in element_name_allowlist
            ),
            ambiguous_specs=tuple(
                annotated_spec
                for annotated_spec in result_superset.ambiguous_specs
                if annotated_spec.element_name in element_name_allowlist
            ),
        )

    def get_metrics(self, metric_references: Iterable[MetricReference]) -> Sequence[Metric]:  # noqa: D102
        return tuple(self.get_metric(metric_reference) for metric_reference in metric_references)

    @cached_property
    def metric_references(self) -> OrderedSet[MetricReference]:  # noqa: D102
        return FrozenOrderedSet(sorted(self._metrics.keys()))

    def get_metric(self, metric_reference: MetricReference) -> Metric:  # noqa: D102
        metric = self._metrics.get(MetricReference(metric_reference.element_name))
        if metric is None:
            raise MetricNotFoundError(LazyFormat("The given metric is not known", metric_reference=metric_reference))
        return metric

    def get_time_dimension_name_to_grain(
        self, simple_metric_reference: MetricReference
    ) -> Mapping[str, TimeGranularity]:
        """Return the time dimensions in the semantic model where the simple metric is defined."""
        simple_metric_input = self.get_simple_metric_input(MetricReference(simple_metric_reference.element_name))
        return self._manifest_object_lookup.model_id_to_simple_metric_model_lookup[
            simple_metric_input.model_id
        ].time_dimension_name_to_grain

    def get_simple_metric_input(self, simple_metric_reference: MetricReference) -> SimpleMetricInput:
        """Return the input for the simple metric, using the time dimension in the reference if there is one."""
        metric_name = simple_metric_reference.element_name
        simple_metric_input = self._manifest_object_lookup.simple_metric_name_to_input.get(metric_name)
        if simple_metric_input is None:
            raise UnknownMetricError((metric_name,))
        time_dimension = simple_metric_reference.time_dimension
        if time_dimension is None:
            return simple_metric_input

        time_dimension_grain = self.get_time_dimension_name_to_grain(simple_metric_reference).get(time_dimension)
        if time_dimension_grain is None:
            raise EhatInternalError(
                LazyFormat(
                    "The time dimension is not in the semantic model of the metric. This should have been caught when"
                    " resolving the query.",
                    simple_metric_reference=simple_metric_reference,
                )
            )
        return simple_metric_input.with_time_dimension(time_dimension, time_dimension_grain)

    @staticmethod
    def metric_inputs(metric: Metric, include_conversion_metric_input: bool) -> Sequence[MetricInput]:
        """Returns the metric inputs for the given metric."""
        metric_type = metric.type
        metric_inputs: list[MetricInput] = []

        if metric_type is MetricType.SIMPLE:
            pass
        elif metric_type is MetricType.CUMULATIVE:
            cumulative_type_params = metric.type_params.cumulative_type_params
            if cumulative_type_params is None:
                raise EhatInternalError(
                    LazyFormat(
                        "Expected `cumulative_type_params` to be set for a cumulative metric",
                        complex_metric=metric,
                    )
                )

            input_metric_for_cumulative_metric = cumulative_type_params.metric
            if input_metric_for_cumulative_metric is None:
                raise EhatInternalError(
                    LazyFormat(
                        "Expected `metric` to be set for a cumulative metric",
                        complex_metric=metric,
                    )
                )

            metric_inputs.append(input_metric_for_cumulative_metric)
        elif metric_type is MetricType.RATIO:
            numerator = metric.type_params.numerator
            if numerator is None:
                raise EhatInternalError(
                    LazyFormat(
                        "Expected `numerator` to be set for a ratio metric",
                        complex_metric=metric,
                    )
                )
            metric_inputs.append(numerator)

            denominator = metric.type_params.denominator
            if denominator is None:
                raise EhatInternalError(
                    LazyFormat(
                        "Expected `denominator` to be set for a ratio metric",
                        complex_metric=metric,
                    )
                )
            metric_inputs.append(denominator)
        elif metric_type is MetricType.CONVERSION:
            conversion_type_params = metric.type_params.conversion_type_params
            if conversion_type_params is None:
                raise EhatInternalError(
                    LazyFormat(
                        "Expected `conversion_type_params` to be set for a conversion metric",
                        complex_metric=metric,
                    )
                )
            base_metric = conversion_type_params.base_metric
            if base_metric is None:
                raise EhatInternalError(
                    LazyFormat("Expected `base_metric` to be set for a conversion metric", complex_metric=metric)
                )
            metric_inputs.append(base_metric)

            if include_conversion_metric_input:
                conversion_metric = conversion_type_params.conversion_metric
                if conversion_metric is None:
                    raise EhatInternalError(
                        LazyFormat(
                            "Expected `conversion_metric` to be set for a conversion metric", complex_metric=metric
                        )
                    )
                metric_inputs.append(conversion_metric)

        elif metric_type is MetricType.DERIVED:
            metrics = metric.type_params.metrics
            if not metrics:
                raise EhatInternalError(
                    LazyFormat("Expected `metrics` to be set for a derived metric", derived_metric=metric)
                )
            metric_inputs.extend(metrics)
        else:
            assert_values_exhausted(metric_type)

        return metric_inputs

    def get_aggregation_time_dimension_specs(self, metric_reference: MetricReference) -> OrderedSet[TimeDimensionSpec]:
        """Return the time dimension specs that are used for aggregating the simple metric."""
        cache_key = metric_reference
        result = self._result_cache_for_aggregation_time_dimension_specs.get(cache_key)
        if result:
            return result.value

        metric_inputs = MetricLookup.metric_inputs(
            self.get_metric(metric_reference), include_conversion_metric_input=False
        )
        if len(metric_inputs) > 0:
            intersection_result = MutableOrderedSet(
                self.get_aggregation_time_dimension_specs(metric_reference.input_reference(metric_inputs[0].name))
            )
            for metric_input in metric_inputs[1:]:
                intersection_result.intersection_update(
                    self.get_aggregation_time_dimension_specs(metric_reference.input_reference(metric_input.name))
                )
        else:
            simple_metric_input = self.get_simple_metric_input(metric_reference)
            group_by_item_set = self.get_common_group_by_items(
                metric_references=(metric_reference,),
                set_filter=GroupByItemSetFilter.create(
                    element_name_allowlist=(simple_metric_input.agg_time_dimension_name, METRIC_TIME_ELEMENT_NAME)
                ),
                joins_disallowed=True,
            )
            spec_set = group_specs_by_type(group_by_item_set.specs)
            intersection_result = MutableOrderedSet(spec_set.time_dimension_specs)

        return self._result_cache_for_aggregation_time_dimension_specs.set_and_get(
            cache_key, intersection_result.as_frozen()
        )

    def get_min_queryable_time_granularity(self, metric_reference: MetricReference) -> TimeGranularity:
        """The minimum grain that can be queried with this metric.

        Maps to the largest granularity defined for any of the metric's agg_time_dimensions.
        """
        cache = self._result_cache_for_get_min_queryable_time_granularity
        cache_key = metric_reference
        result = cache.get(cache_key)
        if result:
            return result.value

        metric = self.get_metric(metric_reference)
        metric_type = metric.type

        agg_time_dimension_grains: set[TimeGranularity] = set()

        if metric_type is MetricType.SIMPLE:
            agg_time_dimension_grains.add(self.get_simple_metric_input(metric_reference).agg_time_dimension_grain)
        elif (
            metric_type is MetricType.CONVERSION
            or metric_type is MetricType.DERIVED
            or metric_type is MetricType.RATIO
            or metric_type is MetricType.CUMULATIVE
        ):
            metric_inputs = MetricLookup.metric_inputs(metric, include_conversion_metric_input=True)
            if not metric_inputs:
                raise InvalidManifestException(
                    LazyFormat("Expected `metrics` to be non-empty for a non-simple metric", metric=metric)
                )
            agg_time_dimension_grains.update(
                (
                    self.get_min_queryable_time_granularity(metric_reference.input_reference(metric_input.name))
                    for metric_input in metric_inputs
                )
            )
        else:
            assert_values_exhausted(metric_type)

        if len(agg_time_dimension_grains) == 0:
            raise RuntimeError(
                LazyFormat("Unable to resolve an aggregation-time-dimension grain for the given metric", metric=metric)
            )

        return cache.set_and_get(
            key=cache_key, value=max(agg_time_dimension_grains, key=lambda time_grain: time_grain.to_int())
        )
