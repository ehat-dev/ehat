from __future__ import annotations

import itertools
import logging
from dataclasses import dataclass, replace
from typing import Iterable, Optional, Sequence, Tuple

from metricflow_semantics.errors.error_classes import UnableToSatisfyQueryError
from metricflow_semantics.filters.time_constraint import TimeRangeConstraint
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from metricflow_semantics.model.semantics.element_filter import GroupByItemSetFilter
from metricflow_semantics.specs.entity_spec import EntitySpec
from metricflow_semantics.specs.instance_spec import InstanceSpec, LinkableInstanceSpec
from metricflow_semantics.specs.linkable_spec_set import LinkableSpecSet
from metricflow_semantics.specs.metric_spec import MetricSpec
from metricflow_semantics.specs.non_additive_dimension_spec import NonAdditiveDimensionSpec
from metricflow_semantics.specs.simple_metric_input_spec import JoinToTimeSpineDescription, SimpleMetricRecipe
from metricflow_semantics.specs.spec_set import InstanceSpecSet, group_specs_by_type
from metricflow_semantics.specs.time_dimension_spec import TimeDimensionSpec
from metricflow_semantics.specs.time_window import TimeWindow
from metricflow_semantics.specs.where_filter.where_filter_spec import WhereFilterSpec
from metricflow_semantics.sql.sql_join_type import SqlJoinType
from metricflow_semantics.time.dateutil_adjuster import DateutilTimePeriodAdjuster
from metricflow_semantics.time.granularity import ExpandedTimeGranularity
from metricflow_semantics.time.time_spine_source import TimeSpineSource
from metricflow_semantics.toolkit.collections.ordered_set import FrozenOrderedSet
from metricflow_semantics.toolkit.mf_logging.lazy_formattable import LazyFormat

from metricflow.dataflow.builder.custom_calendar import (
    CustomOffsetProjection,
    alias_time_spine,
    build_period_offset,
    custom_mappings,
    time_spine_projection,
)
from metricflow.dataflow.builder.offset_spine_filter import OffsetSpineFilter
from metricflow.dataflow.builder.simple_metric_input_spec_properties import SimpleMetricInputSpecProperties
from metricflow.dataflow.builder.source_node import SourceNodeBuilder, SourceNodeSet
from metricflow.dataflow.dataflow_plan import DataflowPlanNode
from metricflow.dataflow.nodes.constrain_time import ConstrainTimeRangeNode
from metricflow.dataflow.nodes.filter_elements import SelectorNode
from metricflow.dataflow.nodes.join_to_base import JoinDescription, JoinOnEntitiesNode
from metricflow.dataflow.nodes.join_to_custom_granularity import JoinToCustomGranularityNode
from metricflow.dataflow.nodes.join_to_time_spine import JoinToTimeSpineNode
from metricflow.dataflow.nodes.metric_time_transform import MetricTimeDimensionTransformNode
from metricflow.dataflow.nodes.offset_base_grain_by_custom_grain import OffsetBaseGrainByCustomGrainNode
from metricflow.dataflow.nodes.read_sql_source import ReadSqlSourceNode
from metricflow.dataflow.nodes.semi_additive_join import SemiAdditiveJoinNode
from metricflow.dataflow.nodes.where_filter import WhereFilterNode
from metricflow.dataset.dataset_classes import DataSet
from metricflow.metric_evaluation.metric_query_helper import MetricQueryHelper, OffsetInputAlignment
from metricflow.plan_conversion.to_sql_plan.dataflow_to_subquery import DataflowNodeToSqlSubqueryVisitor
from metricflow_semantic_interfaces.references import MetricReference
from metricflow_semantic_interfaces.type_enums.time_granularity import TimeGranularity

logger = logging.getLogger(__name__)


def preferred_time_spec(specs: Iterable[TimeDimensionSpec]) -> TimeDimensionSpec:
    """Choose the finest join key, preferring complete dates and standard grains."""
    return min(
        specs, key=lambda spec: (spec.date_part is not None, spec.has_custom_grain, spec.base_granularity_sort_key)
    )


@dataclass(frozen=True)
class ShiftedInput:
    """Inputs to aggregation and gap filling after a sequence of date shifts."""

    node: DataflowPlanNode
    # Evaluate the last shift's predicates on its output dates before aggregation.
    filters: tuple[WhereFilterSpec, ...]
    custom_projection: Optional[CustomOffsetProjection]
    # Filled groups can only use values that survived every preceding shift and filter.
    dimension_source: DataflowPlanNode


class MetricInputPlanBuilder:
    """Prepare source rows and join date spines at the input or output grain of a metric."""

    def __init__(  # noqa: D107
        self,
        source_node_set: SourceNodeSet,
        semantic_manifest_lookup: SemanticManifestLookup,
        node_output_resolver: DataflowNodeToSqlSubqueryVisitor,
        source_node_builder: SourceNodeBuilder,
        time_period_adjuster: DateutilTimePeriodAdjuster,
        query_helper: MetricQueryHelper,
    ) -> None:
        self._source_node_set = source_node_set
        self._semantic_model_lookup = semantic_manifest_lookup.semantic_model_lookup
        self._metric_lookup = semantic_manifest_lookup.metric_lookup
        self._node_data_set_resolver = node_output_resolver
        self._source_node_builder = source_node_builder
        self._time_period_adjuster = time_period_adjuster
        self._query_helper = query_helper

    def join_after_aggregation(
        self,
        join_description: JoinToTimeSpineDescription,
        source_node: DataflowPlanNode,
        queried_agg_time_dimension_specs: Sequence[TimeDimensionSpec],
        time_range_constraint: Optional[TimeRangeConstraint],
        dimension_source: DataflowPlanNode,
        spine_filter: Optional[OffsetSpineFilter],
        fill_period: Optional[TimeWindow] = None,
    ) -> DataflowPlanNode:
        """Project the requested periods and evaluate predicates on the actual filled groups."""
        join_spec = preferred_time_spec(queried_agg_time_dimension_specs)
        fill_specs = (*queried_agg_time_dimension_specs, *(spine_filter.hidden_dates if spine_filter else ()))
        time_spine_node = self._build_time_spine_node(
            queried_time_spine_specs=fill_specs,
            time_range_constraint=time_range_constraint,
            where_filter_specs=join_description.time_spine_filter_specs,
            join_on_time_dimension_spec=join_spec,
            # The aggregate is already shifted. Project every output period with the same
            # temporal key, including the first period where no prior facts can exist.
            custom_offset_window=replace(fill_period, count=0) if fill_period else None,
            use_offset_custom_granularity_node=fill_period is not None,
        )
        if fill_period:
            time_spine_node = SelectorNode.create(
                parent_node=time_spine_node,
                include_specs=InstanceSpecSet(time_dimension_specs=fill_specs),
                distinct=True,
            )
        # A grouped dimension can become NULL on a filled row. Keep the filter dates
        # through the left join to evaluate the original expression against that row.
        filled_specs = None
        if spine_filter:
            # Read the aggregated spec set so fill metadata is retained through projection.
            aggregated_specs = self._node_data_set_resolver.get_output_data_set(source_node).instance_set.spec_set
            if set(spine_filter.value_specs).intersection(aggregated_specs.linkable_specs):
                filled_specs = aggregated_specs
        if spine_filter and filled_specs is None:
            time_spine_node = spine_filter.apply(time_spine_node, dimension_source, queried_agg_time_dimension_specs)
        output_node: DataflowPlanNode = JoinToTimeSpineNode.create(
            metric_source_node=source_node,
            time_spine_node=time_spine_node,
            requested_agg_time_dimension_specs=queried_agg_time_dimension_specs,
            filter_time_dimension_specs=spine_filter.hidden_dates if spine_filter and filled_specs is not None else (),
            # Shifted joins use an anchor. An unshifted spine has one row per requested tuple.
            join_on_time_dimension_specs=(join_spec,)
            if join_description.uses_offset
            else queried_agg_time_dimension_specs,
            join_type=join_description.join_type,
            standard_offset_window=join_description.standard_offset_window,
            offset_to_grain=join_description.offset_to_grain,
        )

        # A named, custom or extracted key has already been bounded on the spine. Only
        # standard metric time supports the existing post-join range predicate.
        if time_range_constraint and DataSet.is_time_constraint_spec(join_spec):
            output_node = ConstrainTimeRangeNode.create(
                parent_node=output_node, time_range_constraint=time_range_constraint
            )
        if spine_filter and filled_specs is not None:
            output_node = spine_filter.apply(
                output_node, dimension_source, queried_agg_time_dimension_specs, filled_specs=filled_specs
            )
        return output_node

    def join_nested_offset(
        self,
        queried_agg_time_dimension_specs: Tuple[TimeDimensionSpec, ...],
        queried_linkable_specs: Tuple[LinkableInstanceSpec, ...],
        metric_spec: MetricSpec,
        time_range_constraint: Optional[TimeRangeConstraint],
        metric_source_node: DataflowPlanNode,
    ) -> DataflowPlanNode:
        """Shift completed metric output, then apply predicates that reference the output date."""
        join_spec = preferred_time_spec(queried_agg_time_dimension_specs)
        time_spine_node = self._build_time_spine_node(
            queried_time_spine_specs=queried_agg_time_dimension_specs,
            custom_offset_window=metric_spec.custom_offset_window,
            join_on_time_dimension_spec=join_spec,
            time_range_constraint=time_range_constraint,
        )

        output_node: DataflowPlanNode = JoinToTimeSpineNode.create(
            metric_source_node=metric_source_node,
            time_spine_node=time_spine_node,
            requested_agg_time_dimension_specs=queried_agg_time_dimension_specs,
            join_on_time_dimension_specs=(join_spec,),
            standard_offset_window=metric_spec.standard_offset_window,
            offset_to_grain=metric_spec.offset_to_grain,
            join_type=SqlJoinType.INNER,
        )
        # The `JoinToTimeSpineNode` required base grains for `queried_agg_time_dimension_specs` to be present in
        # the output of `metric_source_node` to do the join. Because the `JoinToTimeSpineNode` passes those to the
        # output, they need to be removed if they were not in the query.
        # Some additional work is needed to consolidate handling of time offset query flow.
        base_grains_for_queried_agg_time_dimension_specs = set(
            spec.with_base_grain() for spec in queried_agg_time_dimension_specs
        )
        specs_added_to_output = base_grains_for_queried_agg_time_dimension_specs.difference(
            queried_agg_time_dimension_specs
        )
        if specs_added_to_output:
            output_node = SelectorNode.create(
                parent_node=output_node,
                include_specs=InstanceSpecSet.create_from_specs(
                    itertools.chain(
                        [metric_spec],
                        queried_linkable_specs,
                    )
                ),
            )

        split = self._query_helper.split_filters_by_aggregation_time_dimension_references(
            metric_spec.reference, metric_spec.where_filter_specs
        )
        output_filters = split.output_time_filters
        if output_filters:
            output_node = WhereFilterNode.create(parent_node=output_node, filter_specs=output_filters)
            if any(not set(predicate.linkable_specs).issubset(queried_linkable_specs) for predicate in output_filters):
                output_node = SelectorNode.create(
                    parent_node=output_node,
                    include_specs=InstanceSpecSet.create_from_specs((metric_spec, *queried_linkable_specs)),
                )
        return output_node

    def _join_before_aggregation(
        self,
        join_description: JoinToTimeSpineDescription,
        input_grain: TimeGranularity,
        queried_agg_time_dimension_specs: Sequence[TimeDimensionSpec],
        metric_source_node: DataflowPlanNode,
        use_offset_custom_granularity_node: bool,
        alignment: OffsetInputAlignment,
        period_filter: Optional[OffsetSpineFilter],
        intermediate: bool,
        time_range_constraint: Optional[TimeRangeConstraint] = None,
    ) -> DataflowPlanNode:
        assert join_description.join_type is SqlJoinType.INNER, (
            f"Expected {SqlJoinType.INNER} for joining to time spine before aggregation. Remove this if there's a "
            f"new use case."
        )

        required_time_spine_specs = (
            queried_agg_time_dimension_specs
            if use_offset_custom_granularity_node
            else TimeDimensionSpec.with_base_grains(queried_agg_time_dimension_specs)
        )
        join_on_time_dimension_spec = self._determine_time_spine_join_spec(
            join_spec_grain=alignment.join_grain or input_grain,
            required_time_spine_specs=required_time_spine_specs,
        )

        if (
            intermediate
            and join_description.offset_to_grain
            and join_on_time_dimension_spec not in required_time_spine_specs
        ):
            # A later lag can require Saturday even when the requested period starts on Monday.
            required_time_spine_specs = (*required_time_spine_specs, join_on_time_dimension_spec)
        period_start = None if intermediate else alignment.period_start
        filter_time_specs = alignment.filter_time_specs
        if period_start:
            filter_time_specs = period_filter.hidden_dates if period_filter else ()
        # The join anchor is projected by the join itself.
        filter_time_specs = tuple(
            spec for spec in filter_time_specs if spec != (period_start or join_on_time_dimension_spec)
        )
        time_spine_node = self._build_time_spine_node(
            queried_time_spine_specs=(*required_time_spine_specs, *filter_time_specs),
            custom_offset_window=join_description.custom_offset_window,
            time_range_constraint=time_range_constraint,
            where_filter_specs=join_description.time_spine_filter_specs,
            join_on_time_dimension_spec=period_start or join_on_time_dimension_spec,
            use_offset_custom_granularity_node=use_offset_custom_granularity_node,
        )
        join = JoinToTimeSpineNode.create(
            metric_source_node=metric_source_node,
            time_spine_node=time_spine_node,
            requested_agg_time_dimension_specs=required_time_spine_specs,
            filter_time_dimension_specs=filter_time_specs,
            period_start_spec=period_start,
            shift_fact_date=alignment.shift_fact_date,
            join_on_time_dimension_specs=(join_on_time_dimension_spec,),
            standard_offset_window=join_description.standard_offset_window,
            offset_to_grain=join_description.offset_to_grain,
            join_type=join_description.join_type,
        )

        if not period_filter:
            return join
        eligible_periods = period_filter.apply(
            time_spine_node, metric_source_node, required_time_spine_specs, period_join=join
        )
        return replace(
            join,
            time_spine_node=eligible_periods,
            parent_nodes=(metric_source_node, eligible_periods),
            filter_time_dimension_specs=(),
            period_value_specs=period_filter.value_specs,
        )

    def base_grain_for_custom_grain(self, custom_grain: str) -> TimeGranularity:
        """Return the base grain for the custom grain."""
        if custom_grain not in self._semantic_model_lookup.custom_granularities:
            raise ValueError(LazyFormat("Custom grain not found in semantic model.", custom_grain=custom_grain))
        return self._semantic_model_lookup.custom_granularities[custom_grain].base_granularity

    def _filter_offset_input(self, source: DataflowPlanNode, filters: tuple[WhereFilterSpec, ...]) -> DataflowPlanNode:
        """Resolve a calendar once, on the date consumed by this predicate."""
        mappings = custom_mappings(LinkableSpecSet(), filters)
        if mappings:
            available = self._node_data_set_resolver.get_output_data_set(source).instance_set.spec_set
            # A date may already come from the source or the preceding spine.
            missing = tuple(spec for spec in mappings if spec not in available.time_dimension_specs)
            if missing:
                return self.build_pre_aggregation_plan(
                    source_node=source,
                    specs_to_keep_for_aggregation=available,
                    custom_granularity_specs=missing,
                    where_filter_specs=filters,
                )
        return WhereFilterNode.create(parent_node=source, filter_specs=filters)

    def apply_input_offsets(
        self,
        source: DataflowPlanNode,
        recipe: SimpleMetricRecipe,
        input_offsets: tuple[MetricSpec, ...],
        spec_properties: SimpleMetricInputSpecProperties,
        aggregation_specs: tuple[TimeDimensionSpec, ...],
        output_constraint: Optional[TimeRangeConstraint],
    ) -> ShiftedInput:
        """Shift facts in order, retaining the input domain of the final shift for gap filling."""
        node = source
        dimension_source = source
        filters: tuple[WhereFilterSpec, ...] = ()
        stages = [(recipe.before_aggregation_time_spine_join_description, recipe.pre_aggregation_filter_specs)]
        stages.extend(
            (
                JoinToTimeSpineDescription(
                    join_type=SqlJoinType.INNER,
                    offset_window=spec.offset_window,
                    offset_to_grain=spec.offset_to_grain,
                ),
                spec.where_filter_specs,
            )
            for spec in input_offsets
        )
        queried_specs = tuple(recipe.queried_agg_time_dimension_specs)
        # A custom offset pairs physical dates. Even a preceding month shift must
        # supply a shifted day, since that day can cross a custom period boundary.
        custom_grains = {
            i: self.base_grain_for_custom_grain(step.custom_offset_window.granularity)
            for i, (step, _) in enumerate(stages)
            if step and step.custom_offset_window
        }
        # Stage 0 belongs to the recipe. Stage i > 0 consumes input_offsets[i - 1].
        # Only the suffix after the final calendar can share a standard period anchor.
        last_custom = max(custom_grains, default=-1)
        standard_alignment = self._query_helper.offset_input_alignment(
            queried_specs,
            aggregation_specs,
            first_join=recipe.before_aggregation_time_spine_join_description if last_custom < 0 else None,
            input_offsets=input_offsets[max(last_custom, 0) :],
        )
        projection = None
        shifted_grain = None
        for index, (join, output_filters) in enumerate(stages):
            if filters:
                node = self._filter_offset_input(node, filters)
            if join:
                final = index == len(stages) - 1
                # A shifted calendar day replaces the original fact timestamp. A later
                # shift must use that day, even if the source also exposes an hour.
                next_grain = custom_grains.get(index) or (
                    TimeGranularity(join.standard_offset_window.granularity)
                    if join.standard_offset_window
                    else join.offset_to_grain
                )
                if shifted_grain and next_grain and next_grain < shifted_grain:
                    raise UnableToSatisfyQueryError(
                        f"Cannot shift a custom calendar date finer than the {shifted_grain.value} grain."
                    )
                shifted_grain = custom_grains.get(index, shifted_grain)
                projection = (
                    CustomOffsetProjection.for_stage(
                        queried_specs, aggregation_specs, output_filters, join.custom_offset_window.granularity, final
                    )
                    if join.custom_offset_window
                    else None
                )
                alignment = standard_alignment
                if index <= last_custom:
                    # Carry only this stage's predicates and the next calendar's physical
                    # key. A consumed hour filter is not an output of a daily calendar.
                    needed = [
                        spec
                        for predicate in output_filters
                        for spec in predicate.linkable_spec_set.time_dimension_specs
                        if not projection and spec in aggregation_specs and spec not in queried_specs
                    ]
                    if index + 1 in custom_grains:
                        needed.append(self._determine_time_spine_join_spec(custom_grains[index + 1], queried_specs))
                    alignment = OffsetInputAlignment(
                        filter_time_specs=tuple(FrozenOrderedSet(needed)),
                        shift_fact_date=join.standard_offset_window is not None,
                    )
                period_filter = None
                # A filled gap may only use values surviving earlier metric filters.
                dimension_source = node
                # Compatible standard periods share an anchor. A custom calendar always
                # joins physical dates before a later shift selects its period start.
                intermediate = not final and alignment.join_grain is None
                if alignment.period_start and not intermediate:
                    period_filter = OffsetSpineFilter.for_period(
                        output_filters, queried_specs, alignment.filter_time_specs
                    )
                    if period_filter:
                        output_filters = tuple(p for p in output_filters if p not in period_filter.predicates)
                node = self._join_before_aggregation(
                    alignment=alignment,
                    period_filter=period_filter,
                    intermediate=intermediate,
                    join_description=join,
                    input_grain=shifted_grain or spec_properties.agg_time_dimension_grain,
                    queried_agg_time_dimension_specs=projection.spine_specs if projection else queried_specs,
                    metric_source_node=node,
                    use_offset_custom_granularity_node=bool(projection and projection.shift_period),
                    # Only the last spine represents output dates, including day-level
                    # lookups for a month offset grouped by a named week.
                    time_range_constraint=output_constraint if final else None,
                )
            filters = output_filters
        return ShiftedInput(node=node, filters=filters, custom_projection=projection, dimension_source=dimension_source)

    def build_pre_aggregation_plan(
        self,
        source_node: DataflowPlanNode,
        specs_to_keep_for_aggregation: InstanceSpecSet,
        join_targets: Sequence[JoinDescription] = (),
        custom_granularity_specs: Sequence[TimeDimensionSpec] = (),
        where_filter_specs: Sequence[WhereFilterSpec] = (),
        time_range_constraint: Optional[TimeRangeConstraint] = None,
        spec_properties: Optional[SimpleMetricInputSpecProperties] = None,
        queried_linkable_specs_for_semi_additive_join: Optional[LinkableSpecSet] = None,
        distinct: bool = False,
    ) -> DataflowPlanNode:
        """Resolve related dimensions, constrain input rows, then project the keys needed for aggregation."""
        output_node = source_node
        non_additive_dimension_spec = spec_properties.non_additive_dimension_spec if spec_properties else None

        if join_targets:
            output_node = JoinOnEntitiesNode.create(left_node=output_node, join_targets=join_targets)

        for custom_granularity_spec in custom_granularity_specs:
            output_node = JoinToCustomGranularityNode.create(
                parent_node=output_node, time_dimension_spec=custom_granularity_spec
            )

        # Filter to specs needed for the rest of the query. This is needed to remove the potential for column name
        # conflicts for elements not needed in the query.
        specs_to_keep_before_constraints = self._get_specs_to_keep_before_constraints(
            output_node=output_node,
            specs_to_keep_for_aggregation=specs_to_keep_for_aggregation,
            where_filter_specs=where_filter_specs,
            time_range_constraint=time_range_constraint,
            spec_properties=spec_properties,
            non_additive_dimension_spec=non_additive_dimension_spec,
        )
        output_node = SelectorNode.create(parent_node=output_node, include_specs=specs_to_keep_before_constraints)

        if len(where_filter_specs) > 0:
            output_node = WhereFilterNode.create(parent_node=output_node, filter_specs=where_filter_specs)

        if time_range_constraint:
            output_node = ConstrainTimeRangeNode.create(
                parent_node=output_node, time_range_constraint=time_range_constraint
            )

        if spec_properties and non_additive_dimension_spec:
            if queried_linkable_specs_for_semi_additive_join is None:
                raise ValueError(
                    "`queried_linkable_specs_for_semi_additive_join` must be provided in when building pre-aggregation plan "
                    "if `non_additive_dimension_spec` is present."
                )
            output_node = self._build_semi_additive_join_node(
                spec_properties=spec_properties,
                queried_linkable_specs=queried_linkable_specs_for_semi_additive_join,
                parent_node=output_node,
            )

        output_node = SelectorNode.create(
            parent_node=output_node, include_specs=specs_to_keep_for_aggregation, distinct=distinct
        )

        return output_node

    def _get_specs_to_keep_before_constraints(
        self,
        output_node: DataflowPlanNode,
        specs_to_keep_for_aggregation: InstanceSpecSet,
        where_filter_specs: Sequence[WhereFilterSpec],
        time_range_constraint: Optional[TimeRangeConstraint],
        spec_properties: Optional[SimpleMetricInputSpecProperties],
        non_additive_dimension_spec: Optional[NonAdditiveDimensionSpec],
    ) -> InstanceSpecSet:
        specs_to_keep_before_constraints = specs_to_keep_for_aggregation
        # Include specs needed for where constraints.
        for where_filter_spec in where_filter_specs:
            specs_to_keep_before_constraints = specs_to_keep_before_constraints.merge(
                where_filter_spec.instance_spec_set
            )
        # Include specs needed for time constraints.
        if time_range_constraint:
            time_constraint_spec = self._node_data_set_resolver.get_output_data_set(
                output_node
            ).metric_time_instance_for_time_constraint.spec
            specs_to_keep_before_constraints = specs_to_keep_before_constraints.merge(
                InstanceSpecSet.create_from_specs((time_constraint_spec,))
            )
        # Include specs needed for the semi-additive join.
        if spec_properties and non_additive_dimension_spec:
            semi_additive_join_specs: Tuple[InstanceSpec, ...] = tuple(
                EntitySpec.create_from_reference(entity_reference)
                for entity_reference in non_additive_dimension_spec.window_grouping_references
            )
            semi_additive_join_specs += (non_additive_dimension_spec.name_as_time_dimension_spec(spec_properties),)
            specs_to_keep_before_constraints = specs_to_keep_before_constraints.merge(
                InstanceSpecSet.create_from_specs(semi_additive_join_specs)
            )
        return specs_to_keep_before_constraints.dedupe()

    def _build_semi_additive_join_node(
        self,
        spec_properties: SimpleMetricInputSpecProperties,
        queried_linkable_specs: LinkableSpecSet,
        parent_node: DataflowPlanNode,
    ) -> SemiAdditiveJoinNode:
        non_additive_dimension_spec = spec_properties.non_additive_dimension_spec
        assert (
            non_additive_dimension_spec
        ), "_build_semi_additive_join_node() should only be called if there is a non_additive_dimension_spec."
        # Only local time dimensions partition snapshots. A joined model can have a date with the same name.
        metric_references = tuple(
            MetricReference(spec.element_name) for spec in spec_properties.simple_metric_input_specs
        )
        if non_additive_dimension_spec.name == spec_properties.agg_time_dimension.element_name:
            # This includes both the model dimension and metric_time at every supported grain and date part.
            window_specs = self._metric_lookup.get_aggregation_time_dimension_specs(metric_references[0])
        else:
            local_items = self._metric_lookup.get_common_group_by_items(
                metric_references=metric_references,
                set_filter=GroupByItemSetFilter.create(element_name_allowlist=(non_additive_dimension_spec.name,)),
                joins_disallowed=True,
            )
            window_specs = FrozenOrderedSet(group_specs_by_type(local_items.specs).time_dimension_specs)
        queried_time_dimension_specs = tuple(
            spec for spec in queried_linkable_specs.time_dimension_specs if spec in window_specs
        )
        time_dimension_spec = non_additive_dimension_spec.name_as_time_dimension_spec(spec_properties)
        window_groupings = non_additive_dimension_spec.window_grouping_references
        return SemiAdditiveJoinNode.create(
            parent_node=parent_node,
            entity_references=window_groupings,
            time_dimension_spec=time_dimension_spec,
            agg_by_function=non_additive_dimension_spec.window_choice,
            queried_time_dimension_specs=queried_time_dimension_specs,
        )

    def _choose_time_spine_sources(
        self, required_time_spine_specs: Sequence[TimeDimensionSpec]
    ) -> Tuple[TimeSpineSource, ...]:
        """Choose the time spine source that can satisfy the required time spine specs."""
        return TimeSpineSource.choose_time_spine_sources(
            required_time_spine_specs=required_time_spine_specs,
            time_spine_sources=self._source_node_builder.time_spine_sources,
        )

    def choose_time_spine_metric_time_nodes(
        self, required_time_spine_specs: Sequence[TimeDimensionSpec]
    ) -> Tuple[MetricTimeDimensionTransformNode, ...]:
        """Return the MetricTimeDimensionTransform time spine node needed to satisfy the specs."""
        time_spine_sources = self._choose_time_spine_sources(required_time_spine_specs)
        return tuple(
            self._source_node_set.time_spine_metric_time_nodes[time_spine_source.base_granularity]
            for time_spine_source in time_spine_sources
        )

    def _choose_time_spine_read_node(self, time_spine_source: TimeSpineSource) -> ReadSqlSourceNode:
        """Return the MetricTimeDimensionTransform time spine node needed to satisfy the specs."""
        return self._source_node_set.time_spine_read_nodes[time_spine_source.base_granularity]

    def _build_time_spine_node(
        self,
        queried_time_spine_specs: Sequence[TimeDimensionSpec],
        join_on_time_dimension_spec: TimeDimensionSpec,
        where_filter_specs: Sequence[WhereFilterSpec] = (),
        time_range_constraint: Optional[TimeRangeConstraint] = None,
        custom_offset_window: Optional[TimeWindow] = None,
        use_offset_custom_granularity_node: bool = False,
    ) -> DataflowPlanNode:
        """Return the time spine node needed to satisfy the specs."""
        required_specs = tuple(queried_time_spine_specs)
        # A whole-period offset already exposes the original base date for the fact join.
        # Only compute a temporal projection of the label for actual filters and bounds.
        if not use_offset_custom_granularity_node and join_on_time_dimension_spec not in required_specs:
            required_specs = (join_on_time_dimension_spec,) + required_specs

        specs_to_keep_for_aggregation = required_specs  # Filter to specs should not include where filter specs

        for filter_spec in where_filter_specs:
            for time_dimension_spec in filter_spec.linkable_spec_set.time_dimension_specs:
                if time_dimension_spec not in required_specs:
                    required_specs += (time_dimension_spec,)

        # A filter-only custom grain must be looked up on the shifted date. An ordinary
        # spine can supply a custom grain directly if the selected source defines it.
        if custom_offset_window:
            available_custom_grains: Sequence[str] = ()
            # Bound the shifted spine before joining a potentially finer fact timestamp.
            constraint_grain = self.base_grain_for_custom_grain(custom_offset_window.granularity)
            if time_range_constraint and constraint_grain > TimeGranularity.SECOND:
                full_periods = self._time_period_adjuster.expand_time_constraint_to_fill_granularity(
                    time_range_constraint, constraint_grain
                )
                if time_range_constraint != full_periods:
                    raise UnableToSatisfyQueryError(
                        f"Custom offsets require complete {constraint_grain.value} periods for time constraints."
                    )
            # A shifted day cannot recover a fact's hour, nor a shifted week its weekday.
            if any(
                (spec.base_granularity is not None and spec.base_granularity < constraint_grain)
                or (spec.date_part is not None and constraint_grain not in spec.date_part.compatible_granularities)
                for spec in required_specs
            ):
                raise UnableToSatisfyQueryError(
                    f"Custom offsets cannot project or filter aggregation time finer than the {constraint_grain.value} "
                    "grain of their calendar."
                )
        else:
            smallest_time_spine_source = self._choose_time_spine_sources(required_specs)[0]
            available_custom_grains = smallest_time_spine_source.custom_grain_names
            constraint_grain = smallest_time_spine_source.base_granularity

        if time_range_constraint and (
            custom_offset_window or not DataSet.is_time_constraint_spec(join_on_time_dimension_spec)
        ):
            required_specs += (
                DataSet.metric_time_dimension_spec(ExpandedTimeGranularity.from_time_granularity(constraint_grain)),
            )

        # A two-hour window grouped by day number still needs that day's midnight from a
        # daily spine. Only expand the spine bucket, leaving the fact predicate exact.
        if (
            time_range_constraint
            and not custom_offset_window
            and all(spec.date_part for spec in specs_to_keep_for_aggregation)
        ):
            time_range_constraint = self._time_period_adjuster.expand_time_constraint_to_fill_granularity(
                time_constraint=time_range_constraint, granularity=max(constraint_grain, TimeGranularity.SECOND)
            )

        if use_offset_custom_granularity_node:
            required_specs = tuple(FrozenOrderedSet(required_specs))
            custom_grain_specs_to_join: tuple[TimeDimensionSpec, ...] = ()
        else:
            required_specs, custom_grain_specs_to_join = time_spine_projection(required_specs, available_custom_grains)
        should_dedupe = False
        if custom_offset_window:
            time_spine_node = self.build_custom_offset_time_spine_node(
                offset_window=custom_offset_window,
                required_time_spine_specs=required_specs,
                use_offset_custom_granularity_node=use_offset_custom_granularity_node,
            )
            specs_to_keep_for_aggregation = self._node_data_set_resolver.get_output_data_set(
                time_spine_node
            ).instance_set.spec_set.time_dimension_specs
        else:
            read_node = self._choose_time_spine_read_node(smallest_time_spine_source)

            time_spine_node = alias_time_spine(read_node, required_specs)
            # If the base grain of the time spine isn't selected, it will have duplicate rows that need deduping.
            should_dedupe = ExpandedTimeGranularity.from_time_granularity(
                smallest_time_spine_source.base_granularity
            ) not in {spec.time_granularity for spec in specs_to_keep_for_aggregation}

        return self.build_pre_aggregation_plan(
            source_node=time_spine_node,
            specs_to_keep_for_aggregation=InstanceSpecSet(time_dimension_specs=specs_to_keep_for_aggregation),
            time_range_constraint=time_range_constraint,
            where_filter_specs=where_filter_specs,
            custom_granularity_specs=custom_grain_specs_to_join,
            distinct=should_dedupe,
        )

    def _get_time_spine_read_node_for_custom_grain(self, custom_grain: str) -> ReadSqlSourceNode:
        """Return the read node for the custom grain."""
        time_spine_sources = self._choose_time_spine_sources(
            (DataSet.metric_time_dimension_spec(self._semantic_model_lookup.custom_granularities[custom_grain]),)
        )
        time_spine_source = time_spine_sources[0]
        return self._choose_time_spine_read_node(time_spine_source)

    def build_custom_offset_time_spine_node(
        self,
        offset_window: TimeWindow,
        required_time_spine_specs: Tuple[TimeDimensionSpec, ...],
        use_offset_custom_granularity_node: bool,
    ) -> DataflowPlanNode:
        """Builds an OffsetByCustomGranularityNode used for custom offset windows."""
        time_spine_read_node = self._get_time_spine_read_node_for_custom_grain(offset_window.granularity)
        if use_offset_custom_granularity_node:
            return build_period_offset(time_spine_read_node, offset_window, required_time_spine_specs)

        return OffsetBaseGrainByCustomGrainNode.create(
            time_spine_node=time_spine_read_node,
            offset_window=offset_window,
            required_time_spine_specs=required_time_spine_specs,
        )

    def _determine_time_spine_join_spec(
        self, join_spec_grain: TimeGranularity, required_time_spine_specs: Sequence[TimeDimensionSpec]
    ) -> TimeDimensionSpec:
        """Determine the spec to join on for a time spine join.

        Defaults to metric_time if it is included in the request, else the agg_time_dimension.
        """
        expanded_grain = ExpandedTimeGranularity.from_time_granularity(join_spec_grain)
        join_on_time_dimension_spec = DataSet.metric_time_dimension_spec(time_granularity=expanded_grain)
        if not LinkableSpecSet(time_dimension_specs=tuple(required_time_spine_specs)).contains_metric_time:
            sample_agg_time_dimension_spec = required_time_spine_specs[0]
            join_on_time_dimension_spec = sample_agg_time_dimension_spec.with_grain(time_granularity=expanded_grain)
        return join_on_time_dimension_spec
