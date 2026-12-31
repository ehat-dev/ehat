from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence
from typing import Optional

from ehat_semantics.errors.custom_grain_not_supported import error_if_not_standard_grain
from ehat_semantics.model.semantics.metric_lookup import MetricLookup
from ehat_semantics.query.group_by_item.filter_spec_resolution.filter_location import WhereFilterLocation
from ehat_semantics.semantic_graph.lookups.manifest_object_lookup import ManifestObjectLookup
from ehat_semantics.specs.column_assoc import ColumnAssociationResolver
from ehat_semantics.specs.instance_spec import LinkableInstanceSpec
from ehat_semantics.specs.metric_spec import MetricSpec
from ehat_semantics.specs.time_window import TimeWindow
from ehat_semantics.specs.where_filter.where_filter_spec import WhereFilterSpec
from ehat_semantics.specs.where_filter.where_filter_spec_factory import WhereFilterSpecFactory

from ehat.metric_evaluation.metric_query_helper import MetricQueryHelper
from ehat.metric_evaluation.plan.me_plan import (
    MetricEvaluationPlan,
)
from ehat.metric_evaluation.plan.query_element import MetricQueryElement
from ehat.plan_conversion.node_processor import PredicatePushdownState
from ehat_semantic_interfaces.references import MetricReference
from ehat_semantic_interfaces.type_enums import TimeGranularity

logger = logging.getLogger(__name__)


class MetricEvaluationPlanner(ABC):
    """ABC for a planner that creates a metric evaluation plan."""

    def __init__(  # noqa: D107
        self,
        manifest_object_lookup: ManifestObjectLookup,
        metric_lookup: MetricLookup,
        column_association_resolver: ColumnAssociationResolver,
    ) -> None:
        self._manifest_object_lookup = manifest_object_lookup
        self._column_association_resolver = column_association_resolver
        self._query_helper = MetricQueryHelper(metric_lookup)

    @abstractmethod
    def build_plan(
        self,
        metric_specs: Sequence[MetricSpec],
        group_by_item_specs: Sequence[LinkableInstanceSpec],
        predicate_pushdown_state: PredicatePushdownState,
        filter_spec_factory: WhereFilterSpecFactory,
    ) -> MetricEvaluationPlan:
        """Builds a plan for the given metrics / group-by items."""
        raise NotImplementedError

    def _input_query_elements(
        self, query_element: MetricQueryElement, filter_spec_factory: WhereFilterSpecFactory
    ) -> Sequence[MetricQueryElement]:
        """Expand a derived metric identically in both evaluation planners."""
        properties, filters = self._query_helper.input_properties_and_filters(query_element)
        input_specs = self._build_input_metric_specs_for_derived_metric(
            metric_reference=query_element.metric_spec.reference,
            additional_filter_specs=filters,
            filter_spec_factory=filter_spec_factory,
        )
        return tuple(MetricQueryElement(metric_spec=spec, query_properties=properties) for spec in input_specs)

    def _build_input_metric_specs_for_derived_metric(
        self,
        metric_reference: MetricReference,
        additional_filter_specs: Iterable[WhereFilterSpec],
        filter_spec_factory: WhereFilterSpecFactory,
    ) -> Sequence[MetricSpec]:
        """For a metric that has input metrics (e.g. derived), return the metric specs for the input."""
        metric = self._manifest_object_lookup.get_metric(metric_reference.element_name)

        # This is the filter that's defined for the metric in the configs.
        metric_definition_filter_specs = filter_spec_factory.create_from_where_filter_intersection(
            filter_location=WhereFilterLocation.for_metric(metric_reference),
            filter_intersection=metric.filter,
        )

        input_metric_specs: list[MetricSpec] = []

        for input_metric in metric.input_metrics:
            where_filter_specs = list(
                filter_spec_factory.create_from_where_filter_intersection(
                    filter_location=WhereFilterLocation.for_input_metric(
                        input_metric_reference=metric_reference.input_reference(input_metric.name)
                    ),
                    filter_intersection=input_metric.filter,
                )
            )
            where_filter_specs.extend(metric_definition_filter_specs)
            where_filter_specs.extend(additional_filter_specs)

            input_metric_offset_to_grain: Optional[TimeGranularity] = None
            if input_metric.offset_to_grain is not None:
                input_metric_offset_to_grain = error_if_not_standard_grain(
                    context=f"Metric({metric.name}).InputMetric({input_metric.name}).offset_to_grain",
                    input_granularity=input_metric.offset_to_grain,
                )

            spec = MetricSpec.create(
                element_name=input_metric.name,
                where_filter_specs=where_filter_specs,
                # With a time dimension, the column would have another name than the one in the metric's expression.
                alias=input_metric.alias
                or (input_metric.name if metric_reference.time_dimension is not None else None),
                offset_window=(
                    TimeWindow(
                        count=input_metric.offset_window.count,
                        granularity=input_metric.offset_window.granularity,
                    )
                    if input_metric.offset_window
                    else None
                ),
                offset_to_grain=input_metric_offset_to_grain,
                time_dimension=metric_reference.time_dimension,
            )
            input_metric_specs.append(spec)
        return input_metric_specs
