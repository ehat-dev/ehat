from __future__ import annotations

import datetime
import itertools
import logging
import time
from dataclasses import replace
from typing import Dict, FrozenSet, Iterable, List, Optional, Sequence, Set, Tuple, Union

from metricflow_semantics.dag.id_prefix import StaticIdPrefix
from metricflow_semantics.dag.mf_dag import DagId
from metricflow_semantics.errors.custom_grain_not_supported import error_if_not_standard_grain
from metricflow_semantics.errors.error_classes import (
    InvalidManifestException,
    MetricFlowInternalError,
    UnableToSatisfyQueryError,
)
from metricflow_semantics.filters.time_constraint import TimeRangeConstraint
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from metricflow_semantics.model.semantics.element_filter import GroupByItemSetFilter
from metricflow_semantics.model.semantics.simple_metric_input import SimpleMetricInput
from metricflow_semantics.naming.linkable_spec_name import StructuredLinkableSpecName
from metricflow_semantics.query.group_by_item.filter_spec_resolution.filter_location import WhereFilterLocation
from metricflow_semantics.query.group_by_item.filter_spec_resolution.filter_spec_lookup import (
    FilterSpecResolutionLookUp,
)
from metricflow_semantics.specs.column_assoc import ColumnAssociationResolver
from metricflow_semantics.specs.constant_property_spec import ConstantPropertySpec
from metricflow_semantics.specs.entity_spec import EntitySpec
from metricflow_semantics.specs.instance_spec import InstanceSpec, LinkableInstanceSpec
from metricflow_semantics.specs.linkable_spec_set import LinkableSpecSet
from metricflow_semantics.specs.metadata_spec import MetadataSpec
from metricflow_semantics.specs.metric_spec import MetricSpec
from metricflow_semantics.specs.non_additive_dimension_spec import NonAdditiveDimensionSpec
from metricflow_semantics.specs.order_by_spec import OrderBySpec
from metricflow_semantics.specs.query_spec import MetricFlowQuerySpec
from metricflow_semantics.specs.simple_metric_input_spec import (
    CumulativeDescription,
    JoinToTimeSpineDescription,
    SimpleMetricInputSpec,
    SimpleMetricRecipe,
)
from metricflow_semantics.specs.spec_set import InstanceSpecSet, group_specs_by_type
from metricflow_semantics.specs.time_dimension_spec import TimeDimensionSpec
from metricflow_semantics.specs.time_window import TimeWindow
from metricflow_semantics.specs.where_filter.where_filter_spec import WhereFilterSpec
from metricflow_semantics.specs.where_filter.where_filter_spec_factory import WhereFilterSpecFactory
from metricflow_semantics.sql.sql_join_type import SqlJoinType
from metricflow_semantics.sql.sql_table import SqlTable
from metricflow_semantics.time.dateutil_adjuster import DateutilTimePeriodAdjuster
from metricflow_semantics.time.granularity import ExpandedTimeGranularity
from metricflow_semantics.time.time_spine_source import TimeSpineSource
from metricflow_semantics.toolkit.cache.result_cache import ResultCache
from metricflow_semantics.toolkit.collections.ordered_set import FrozenOrderedSet, OrderedSet
from metricflow_semantics.toolkit.mf_graph.path_finding.pathfinder import MetricFlowPathfinder
from metricflow_semantics.toolkit.mf_graph.path_finding.weight_function import EdgeCountWeightFunction
from metricflow_semantics.toolkit.mf_logging.lazy_formattable import LazyFormat
from metricflow_semantics.toolkit.mf_logging.pretty_print import mf_pformat
from metricflow_semantics.toolkit.performance_helpers import ExecutionTimer, mf_log_duration
from metricflow_semantics.toolkit.string_helpers import mf_indent
from typing_extensions import override

from metricflow.dataflow.builder import conversion_offset
from metricflow.dataflow.builder.aggregation_helper import NullFillValueMapping
from metricflow.dataflow.builder.builder_cache import (
    BuildAnyMetricOutputNodeInput,
    DataflowPlanBuilderCache,
    DataflowPlanOptionSet,
    FindSourceNodeRecipeInput,
    FindSourceNodeRecipeResult,
    MetricQueryDescriptor,
)
from metricflow.dataflow.builder.conversion import conversion_aggregation_recipes
from metricflow.dataflow.builder.node_evaluator import (
    LinkableInstanceSatisfiabilityEvaluation,
    NodeEvaluatorForLinkableInstances,
)
from metricflow.dataflow.builder.simple_metric_input_spec_properties import SimpleMetricInputSpecProperties
from metricflow.dataflow.builder.source_node import SourceNodeBuilder, SourceNodeSet
from metricflow.dataflow.builder.source_node_recipe import SourceNodeRecipe
from metricflow.dataflow.builder.time_spine_projection import alias_time_spine, time_spine_projection
from metricflow.dataflow.dataflow_plan import (
    DataflowPlan,
    DataflowPlanNode,
)
from metricflow.dataflow.nodes.add_generated_uuid import AddGeneratedUuidColumnNode
from metricflow.dataflow.nodes.aggregate_simple_metric_inputs import AggregateSimpleMetricInputsNode
from metricflow.dataflow.nodes.alias_specs import AliasSpecsNode, SpecToAlias
from metricflow.dataflow.nodes.combine_aggregated_outputs import CombineAggregatedOutputsNode
from metricflow.dataflow.nodes.compute_metrics import ComputeMetricsNode
from metricflow.dataflow.nodes.constrain_time import ConstrainTimeRangeNode
from metricflow.dataflow.nodes.filter_elements import SelectorNode
from metricflow.dataflow.nodes.join_conversion_events import JoinConversionEventsNode
from metricflow.dataflow.nodes.join_over_time import JoinOverTimeRangeNode
from metricflow.dataflow.nodes.join_to_base import JoinDescription, JoinOnEntitiesNode
from metricflow.dataflow.nodes.join_to_custom_granularity import JoinToCustomGranularityNode
from metricflow.dataflow.nodes.join_to_time_spine import JoinToTimeSpineNode
from metricflow.dataflow.nodes.metric_time_transform import MetricTimeDimensionTransformNode
from metricflow.dataflow.nodes.min_max import MinMaxNode
from metricflow.dataflow.nodes.offset_base_grain_by_custom_grain import OffsetBaseGrainByCustomGrainNode
from metricflow.dataflow.nodes.offset_custom_granularity import OffsetCustomGranularityNode
from metricflow.dataflow.nodes.order_by_limit import OrderByLimitNode
from metricflow.dataflow.nodes.read_sql_source import ReadSqlSourceNode
from metricflow.dataflow.nodes.semi_additive_join import SemiAdditiveJoinNode
from metricflow.dataflow.nodes.where_filter import WhereFilterNode
from metricflow.dataflow.nodes.window_reaggregation_node import WindowReaggregationNode
from metricflow.dataflow.nodes.write_to_data_table import WriteToResultDataTableNode
from metricflow.dataflow.nodes.write_to_table import WriteToResultTableNode
from metricflow.dataflow.optimizer.dataflow_optimizer_factory import (
    DataflowPlanOptimization,
    DataflowPlanOptimizerFactory,
)
from metricflow.dataset.dataset_classes import DataSet
from metricflow.metric_evaluation.dfs_me_planner import DepthFirstSearchMetricEvaluationPlanner
from metricflow.metric_evaluation.me_plan_table_formatter import MetricEvaluationPlanTableFormatter
from metricflow.metric_evaluation.metric_query_helper import MetricQueryHelper, OffsetInputAlignment
from metricflow.metric_evaluation.metric_query_planner import MetricEvaluationPlanner
from metricflow.metric_evaluation.passthrough.passthrough_me_planner import PassThroughMetricEvaluationPlanner
from metricflow.metric_evaluation.plan.me_edges import MetricQueryDependencyEdge
from metricflow.metric_evaluation.plan.me_labels import TopLevelQueryLabel
from metricflow.metric_evaluation.plan.me_nodes import (
    ConversionMetricQueryNode,
    CumulativeMetricQueryNode,
    DerivedMetricsQueryNode,
    MetricQueryNode,
    MetricQueryNodeVisitor,
    SimpleMetricsQueryNode,
    TopLevelQueryNode,
)
from metricflow.metric_evaluation.plan.me_path import MutableMetricEvaluationPath
from metricflow.metric_evaluation.plan.me_plan import (
    MetricEvaluationPlan,
)
from metricflow.plan_conversion.node_processor import (
    PredicateInputType,
    PredicatePushdownState,
    PreJoinNodeProcessor,
)
from metricflow.plan_conversion.to_sql_plan.dataflow_to_subquery import DataflowNodeToSqlSubqueryVisitor
from metricflow_semantic_interfaces import type_enums
from metricflow_semantic_interfaces.protocols.metric import (
    ConstantPropertyInput,
    ConversionTypeParams,
    MetricType,
)
from metricflow_semantic_interfaces.references import MetricReference
from metricflow_semantic_interfaces.type_enums.aggregation_type import AggregationType
from metricflow_semantic_interfaces.type_enums.time_granularity import TimeGranularity
from metricflow_semantic_interfaces.validations.unique_valid_name import MetricFlowReservedKeywords

logger = logging.getLogger(__name__)


class DataflowPlanBuilder:
    """Builds a dataflow plan to satisfy a given query."""

    def __init__(  # noqa: D107
        self,
        source_node_set: SourceNodeSet,
        semantic_manifest_lookup: SemanticManifestLookup,
        node_output_resolver: DataflowNodeToSqlSubqueryVisitor,
        column_association_resolver: ColumnAssociationResolver,
        source_node_builder: SourceNodeBuilder,
        dataflow_plan_builder_cache: Optional[DataflowPlanBuilderCache] = None,
    ) -> None:
        self._semantic_model_lookup = semantic_manifest_lookup.semantic_model_lookup
        self._metric_lookup = semantic_manifest_lookup.metric_lookup
        self._manifest_object_lookup = semantic_manifest_lookup.manifest_object_lookup

        self._metric_time_dimension_reference = DataSet.metric_time_dimension_reference()
        self._source_node_set = source_node_set
        self._column_association_resolver = column_association_resolver
        self._node_data_set_resolver = node_output_resolver
        self._source_node_builder = source_node_builder
        self._time_period_adjuster = DateutilTimePeriodAdjuster()
        self._cache = dataflow_plan_builder_cache or DataflowPlanBuilderCache()
        self._metric_evaluation_plan_formatter = MetricEvaluationPlanTableFormatter()
        self._query_helper = MetricQueryHelper(metric_lookup=semantic_manifest_lookup.metric_lookup)

    def build_plan(
        self,
        query_spec: MetricFlowQuerySpec,
        output_sql_table: Optional[SqlTable] = None,
        output_selection_specs: Optional[InstanceSpecSet] = None,
        optimizations: FrozenSet[DataflowPlanOptimization] = frozenset(),
        me_plan_override: Optional[MetricEvaluationPlan] = None,
    ) -> DataflowPlan:
        """Generate a plan for reading the results of a query with the given spec into a data_table or table."""
        option_set = DataflowPlanOptionSet(
            optimizations=frozenset(optimizations),
            output_group_by_metric_instances=False,
        )
        metrics_output_node = self._build_query_output_node(
            query_spec=query_spec,
            option_set=option_set,
            me_plan_override=me_plan_override,
        )

        if output_selection_specs is not None:
            metrics_output_node = SelectorNode.create(
                parent_node=metrics_output_node, include_specs=output_selection_specs
            )

        sink_node = DataflowPlanBuilder.build_sink_node(
            parent_node=metrics_output_node,
            desired_output_metric_specs=query_spec.metric_specs,
            desired_output_group_by_item_specs=(
                query_spec.dimension_specs + query_spec.time_dimension_specs + query_spec.entity_specs
            ),
            order_by_specs=query_spec.order_by_specs,
            output_sql_table=output_sql_table,
            limit=query_spec.limit,
        )

        plan_id = DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX)
        plan = DataflowPlan(sink_nodes=[sink_node], plan_id=plan_id)
        optimized_plan = self._optimize_plan(plan=plan, option_set=option_set)
        logger.debug(LazyFormat("Generated final plan", optimized_plan=lambda: optimized_plan.structure_text()))
        return optimized_plan

    def _build_query_output_node(
        self,
        query_spec: MetricFlowQuerySpec,
        option_set: DataflowPlanOptionSet,
        me_plan_override: Optional[MetricEvaluationPlan] = None,
    ) -> DataflowPlanNode:
        """Build SQL output node from query inputs. May be used to build query DFP or source node.

        If `me_plan_override` is provided, it's used instead of generating one (for testing).
        """
        for metric_spec in query_spec.metric_specs:
            if (
                len(metric_spec.where_filter_specs) > 0
                or metric_spec.offset_to_grain is not None
                or metric_spec.offset_window is not None
            ):
                raise ValueError(
                    f"The metric specs in the query spec should not contain any metric modifiers. Got: {metric_spec}"
                )

        filter_spec_factory = WhereFilterSpecFactory(
            column_association_resolver=self._column_association_resolver,
            spec_resolution_lookup=query_spec.filter_spec_resolution_lookup,
            custom_grain_names=self._semantic_model_lookup.custom_granularity_names,
        )

        query_level_filter_specs = tuple(
            filter_spec_factory.create_from_where_filter_intersection(
                filter_location=WhereFilterLocation.for_query(
                    tuple(metric_spec.reference for metric_spec in query_spec.metric_specs)
                ),
                filter_intersection=query_spec.filter_intersection,
            )
        )

        option_set = replace(option_set, query_filter_specs=query_level_filter_specs)
        predicate_pushdown_state = PredicatePushdownState.create(
            time_range_constraint=query_spec.time_range_constraint,
            where_filter_specs=(),
            pushdown_enabled_types=frozenset({PredicateInputType.TIME_RANGE_CONSTRAINT}),
        )

        metric_specs = tuple(
            MetricSpec.create(
                element_name=metric_spec.element_name,
                where_filter_specs=query_level_filter_specs,
            )
            for metric_spec in query_spec.metric_specs
        )

        group_by_item_specs_without_aliases = query_spec.linkable_specs.without_aliases

        if me_plan_override is None:
            me_planner: MetricEvaluationPlanner
            if DataflowPlanOptimization.PASSTHROUGH_METRIC_EVALUATION in option_set.optimizations:
                me_planner = PassThroughMetricEvaluationPlanner(
                    manifest_object_lookup=self._manifest_object_lookup,
                    metric_lookup=self._metric_lookup,
                    column_association_resolver=self._column_association_resolver,
                )
            else:
                me_planner = DepthFirstSearchMetricEvaluationPlanner(
                    manifest_object_lookup=self._manifest_object_lookup,
                    metric_lookup=self._metric_lookup,
                    column_association_resolver=self._column_association_resolver,
                )

            me_plan_override = me_planner.build_plan(
                metric_specs=metric_specs,
                group_by_item_specs=group_by_item_specs_without_aliases.as_tuple,
                predicate_pushdown_state=predicate_pushdown_state,
                filter_spec_factory=filter_spec_factory,
            )
            logger.debug(
                LazyFormat(
                    "Generated metric evaluation plan",
                    planner_class=me_planner.__class__.__name__,
                    me_plan=lambda: self._metric_evaluation_plan_formatter.format_plan(me_plan_override),
                )
            )
        else:
            logger.debug(
                LazyFormat(
                    "Using provided metric evaluation plan",
                    me_plan=lambda: self._metric_evaluation_plan_formatter.format_plan(me_plan_override),
                )
            )
        # To convert the metric evaluation plan to a dataflow plan, visit the nodes in the metric evaluation plan in
        # DFS order i.e. for a given evaluation plan node A, convert the sources of A to the corresponding dataflow,
        # then use those converted nodes as inputs to build the dataflow that corresponds to A.
        top_level_query_node = me_plan_override.node_with_label(TopLevelQueryLabel.get_instance())
        # On visit, the metric evaluation plan node is mapped to a dataflow branch and stored here.
        query_node_to_dataflow_node: dict[MetricQueryNode, DataflowPlanNode] = {}

        # Handling of `output_group_by_metric_instances` is currently odd because the flag only applies to the direct
        # source nodes of the query node. This needs to be simplified by changing how
        # `output_group_by_metric_instances` is implemented to use a dedicated dataflow node.
        nodes_to_output_group_by_metric_instances: set[MetricQueryNode] = set()
        if option_set.output_group_by_metric_instances:
            nodes_to_output_group_by_metric_instances.update(me_plan_override.successors(top_level_query_node))

        simple_metric_node_cache: ResultCache[BuildAnyMetricOutputNodeInput, DataflowPlanNode] = ResultCache()
        # Instead of the pathfinder, this could also be handled using a recursive function, but having the path can
        # aid debugging.
        pathfinder: MetricFlowPathfinder[
            MetricQueryNode, MetricQueryDependencyEdge, MutableMetricEvaluationPath
        ] = MetricFlowPathfinder()
        weight_function: EdgeCountWeightFunction[
            MetricQueryNode, MetricQueryDependencyEdge, MutableMetricEvaluationPath
        ] = EdgeCountWeightFunction()

        mutable_path = MutableMetricEvaluationPath.create(top_level_query_node)
        for path in pathfinder.find_paths_dfs(
            graph=me_plan_override,
            initial_path=mutable_path,
            target_nodes=None,
            weight_function=weight_function,
            max_path_weight=MetricEvaluationPlan.MAX_METRIC_DEFINITION_RECURSION_DEPTH,
        ):
            if len(path.nodes) == 0:
                raise MetricFlowInternalError(
                    LazyFormat("DFS traversal should have yielded non-empty paths", path=path)
                )
            current_query_node = path.nodes[-1]

            if current_query_node in query_node_to_dataflow_node:
                continue

            input_dataflow_plan_nodes: list[DataflowPlanNode] = []
            for source_query_node in me_plan_override.source_nodes(current_query_node):
                input_dataflow_plan_node = query_node_to_dataflow_node.get(source_query_node)
                if input_dataflow_plan_node is None:
                    raise MetricFlowInternalError(
                        LazyFormat(
                            "A dataflow node has not been generated for given metric evaluation node. This indicates an"
                            " error in traversal.",
                            source_query_node=source_query_node,
                            valid_nodes=query_node_to_dataflow_node.keys(),
                        )
                    )
                input_dataflow_plan_nodes.append(input_dataflow_plan_node)

            dataflow_plan_node = current_query_node.accept(
                DataflowPlanBuilder._EvaluationNodeToDataflowNodeConverter(
                    dataflow_plan_builder=self,
                    filter_spec_factory=filter_spec_factory,
                    input_dataflow_plan_nodes=input_dataflow_plan_nodes,
                    option_set=option_set.with_output_group_by_metric_instances(
                        current_query_node in nodes_to_output_group_by_metric_instances
                    ),
                    simple_metric_node_cache=simple_metric_node_cache,
                )
            )
            query_node_to_dataflow_node[current_query_node] = dataflow_plan_node

        output_node = query_node_to_dataflow_node.get(top_level_query_node)

        if output_node is None:
            raise RuntimeError(
                LazyFormat(
                    "A dataflow plan node was not created for the top level query node."
                    " This indicates an error in graph traversal.",
                    top_level_query_node=top_level_query_node,
                    mapped_query_nodes=list(query_node_to_dataflow_node),
                )
            )

        return output_node

    def _optimize_plan(self, plan: DataflowPlan, option_set: DataflowPlanOptionSet) -> DataflowPlan:
        optimizer_factory = DataflowPlanOptimizerFactory(self._node_data_set_resolver)
        for optimizer in optimizer_factory.get_optimizers(option_set.optimizations):
            logger.debug(LazyFormat(lambda: f"Applying optimizer: {optimizer.__class__.__name__}"))
            try:
                plan = optimizer.optimize(plan)
                logger.debug(
                    LazyFormat(
                        lambda: f"After applying optimizer {optimizer.__class__.__name__}, the dataflow plan is:\n"
                        f"{mf_indent(plan.structure_text())}"
                    )
                )
            except Exception:
                logger.exception(f"Got an exception applying {optimizer.__class__.__name__}")

        return plan

    def _get_minimum_metric_time_spec_for_metric(self, metric_reference: MetricReference) -> TimeDimensionSpec:
        """Gets the minimum metric time spec for the given metric reference."""
        min_granularity = ExpandedTimeGranularity.from_time_granularity(
            self._metric_lookup.get_min_queryable_time_granularity(metric_reference)
        )
        return DataSet.metric_time_dimension_spec(min_granularity)

    def _build_aggregated_conversion_node(
        self,
        metric_spec: MetricSpec,
        base_simple_metric_recipe: SimpleMetricRecipe,
        conversion_simple_metric_recipe: SimpleMetricRecipe,
        calculation: type_enums.ConversionCalculationType,
        option_set: DataflowPlanOptionSet,
        entity_spec: EntitySpec,
        window: Optional[TimeWindow],
        queried_linkable_specs: LinkableSpecSet,
        predicate_pushdown_state: PredicatePushdownState,
        constant_properties: Optional[Sequence[ConstantPropertyInput]] = None,
    ) -> DataflowPlanNode:
        """Builds a node that contains aggregated values of conversions and opportunities."""
        # Only opportunities inherit the requested date range. A qualifying conversion
        # can happen after that range but still fall within its opportunity's window.
        disabled_pushdown_state = PredicatePushdownState.with_pushdown_disabled()

        # The time range and the date filters in the query select the opportunities to show. They can't change which
        # opportunity gets a conversion, so apply them after the match. e.g. for signups on January 3 and 7 and a purchase
        # on January 7, a range that ends on January 6 must not move the purchase to the January 3 signup.
        # Only the start of the range is safe to apply early, as the match prefers later opportunities.
        time_range_constraint = predicate_pushdown_state.time_range_constraint
        time_range_only_pushdown_state = PredicatePushdownState.create(
            time_range_constraint=time_range_constraint,
            where_filter_specs=tuple(),
            pushdown_enabled_types=frozenset([PredicateInputType.TIME_RANGE_CONSTRAINT]),
        )
        match_pushdown_state = PredicatePushdownState.create(
            time_range_constraint=TimeRangeConstraint(
                start_time=time_range_constraint.start_time, end_time=TimeRangeConstraint.ALL_TIME_END()
            )
            if time_range_constraint is not None
            else None,
            where_filter_specs=tuple(),
            pushdown_enabled_types=frozenset([PredicateInputType.TIME_RANGE_CONSTRAINT]),
        )

        # Keep the event predicates separate from filters used to fill dates after aggregation.
        base_filters = base_simple_metric_recipe.combined_filter_specs
        conversion_filters = conversion_simple_metric_recipe.pre_aggregation_filter_specs
        # With an offset, `base_filters` leaves out the date filters that apply after the shift.
        date_filter_specs = self._query_helper.split_filters_by_aggregation_time_dimension_references(
            metric_reference=metric_spec.reference,
            filter_specs=tuple(
                filter_spec for filter_spec in metric_spec.where_filter_specs if filter_spec in base_filters
            ),
        ).filters_with_only_agg_time_dimension_references
        base_simple_metric_recipe, matched_aggregation_recipe = conversion_aggregation_recipes(
            recipe=conversion_simple_metric_recipe,
            base_recipe=base_simple_metric_recipe,
            query_helper=self._query_helper,
        )

        base_required_linkable_specs = self.__get_required_linkable_specs(
            queried_linkable_specs=queried_linkable_specs,
            filter_specs=base_filters,
        )
        base_spec = SimpleMetricInputSpec(
            element_name=base_simple_metric_recipe.simple_metric_input.name,
        )

        base_source_node_recipe = self._find_source_node_recipe(
            FindSourceNodeRecipeInput(
                simple_metric_input_specs=(
                    SimpleMetricInputSpec(
                        element_name=base_simple_metric_recipe.simple_metric_input.name,
                    ),
                ),
                predicate_pushdown_state=match_pushdown_state,
                linkable_spec_set=base_required_linkable_specs,
                optimizations=option_set.optimizations,
            )
        )
        logger.debug(
            LazyFormat("Got recipe for base input metric aggregation", base_source_node_recipe=base_source_node_recipe)
        )
        conversion_spec = SimpleMetricInputSpec(
            element_name=conversion_simple_metric_recipe.simple_metric_input.name,
        )
        conversion_required_specs = self.__get_required_linkable_specs(
            queried_linkable_specs=LinkableSpecSet(), filter_specs=conversion_filters
        )
        conversion_source_node_recipe = self._find_source_node_recipe(
            FindSourceNodeRecipeInput(
                simple_metric_input_specs=(conversion_spec,),
                predicate_pushdown_state=disabled_pushdown_state,
                linkable_spec_set=conversion_required_specs,
                optimizations=option_set.optimizations,
            )
        )
        logger.debug(
            LazyFormat(
                lambda: f"Recipe for input conversion metric aggregation:\n{mf_pformat(conversion_source_node_recipe)}"
            )
        )
        if base_source_node_recipe is None:
            raise UnableToSatisfyQueryError(
                f"Unable to join all items in request. Measure: {base_simple_metric_recipe}; Specs to join: {base_required_linkable_specs}"
            )
        if conversion_source_node_recipe is None:
            raise UnableToSatisfyQueryError(
                f"Unable to build dataflow plan for input conversion metric: {conversion_simple_metric_recipe}"
            )

        # Rates need a denominator and grouped counts need groups with no conversions. For a
        # single count the opportunities are only needed for event attribution below.
        aggregated_base_metric_input_node = None
        if calculation != type_enums.ConversionCalculationType.CONVERSIONS or queried_linkable_specs:
            aggregated_base_metric_input_node = self.build_aggregated_simple_metric_input(
                simple_metric_recipe=base_simple_metric_recipe,
                predicate_pushdown_state=predicate_pushdown_state,
                option_set=option_set,
            )

        # Get the time dimension used to calculate the conversion window
        # Currently, both the base/conversion input metrics uses metric_time as it's the default agg time dimension.
        # However, eventually, there can be user-specified time dimensions used for this calculation.
        min_metric_time_spec = self._get_minimum_metric_time_spec_for_metric(metric_spec.reference)

        # Filter the source nodes with only the required specs needed for the calculation
        constant_property_specs = []
        required_local_specs = [base_spec, entity_spec, min_metric_time_spec] + list(
            base_source_node_recipe.required_local_linkable_specs.as_tuple
        )
        for constant_property in constant_properties or []:
            base_property_spec = self._semantic_model_lookup.get_element_spec_for_name(constant_property.base_property)
            conversion_property_spec = self._semantic_model_lookup.get_element_spec_for_name(
                constant_property.conversion_property
            )
            required_local_specs.append(base_property_spec)
            constant_property_specs.append(
                ConstantPropertySpec(base_spec=base_property_spec, conversion_spec=conversion_property_spec)
            )

        # Filter before UUID assignment and attribution. Only the matching keys and value survive the
        # join, and metric_time will refer to the base event afterwards.
        conversion_source = conversion_source_node_recipe.source_node
        if conversion_filters:
            conversion_source = self._build_pre_aggregation_plan(
                source_node=conversion_source,
                join_targets=conversion_source_node_recipe.join_targets,
                specs_to_keep_for_aggregation=InstanceSpecSet.create_from_specs(
                    (
                        conversion_spec,
                        entity_spec,
                        min_metric_time_spec,
                        *(prop.conversion_spec for prop in constant_property_specs),
                    )
                ),
                custom_granularity_specs=conversion_required_specs.time_dimension_specs_with_custom_grain,
                where_filter_specs=conversion_filters,
            )
        unaggregated_conversion_input_metric_node = AddGeneratedUuidColumnNode.create(parent_node=conversion_source)

        # Build the unaggregated base input metric node for computing conversions
        unaggregated_base_input_metric_node = self._build_pre_aggregation_plan(
            source_node=base_source_node_recipe.source_node,
            join_targets=base_source_node_recipe.join_targets,
            specs_to_keep_for_aggregation=group_specs_by_type(required_local_specs)
            .merge(base_required_linkable_specs.as_instance_spec_set)
            .dedupe(),
            custom_granularity_specs=base_required_linkable_specs.time_dimension_specs_with_custom_grain,
            where_filter_specs=tuple(
                filter_spec for filter_spec in base_filters if filter_spec not in date_filter_specs
            ),
        )

        # Gets the successful conversions using JoinConversionEventsNode
        # The base events are only constrained by the start of the time range. Both the base and conversion events could be
        # constrained further, where we adjust the end of the time range by the window size similar to cumulative, but
        # adjusted in the opposite direction.
        join_conversion_node: DataflowPlanNode = JoinConversionEventsNode.create(
            base_node=unaggregated_base_input_metric_node,
            base_time_dimension_spec=min_metric_time_spec,
            conversion_node=unaggregated_conversion_input_metric_node,
            conversion_simple_metric_input_spec=conversion_spec,
            conversion_time_dimension_spec=min_metric_time_spec,
            unique_identifier_keys=(MetadataSpec(MetricFlowReservedKeywords.MF_INTERNAL_UUID.value),),
            entity_spec=entity_spec,
            window=window,
            constant_properties=constant_property_specs,
        )
        if date_filter_specs:
            join_conversion_node = WhereFilterNode.create(
                parent_node=join_conversion_node, filter_specs=date_filter_specs
            )
        if time_range_constraint is not None:
            join_conversion_node = ConstrainTimeRangeNode.create(
                parent_node=join_conversion_node, time_range_constraint=time_range_constraint
            )

        # Aggregate the conversion events with the JoinConversionEventsNode as the source node.
        recipe_with_join_conversion_source_node = SourceNodeRecipe(
            source_node=join_conversion_node,
            required_local_linkable_specs=queried_linkable_specs,
            join_linkable_instances_recipes=(),
            all_linkable_specs_required_for_source_nodes=queried_linkable_specs,
        )
        # Matched events now carry the opportunity date. Bounds apply to any newly filled
        # dates on the output spine, never to the purchase dates used for attribution.
        aggregated_conversions_node = self.build_aggregated_simple_metric_input(
            simple_metric_recipe=matched_aggregation_recipe,
            predicate_pushdown_state=time_range_only_pushdown_state,
            option_set=option_set,
            source_node_recipe=recipe_with_join_conversion_source_node,
        )

        if aggregated_base_metric_input_node is None:
            return aggregated_conversions_node

        return CombineAggregatedOutputsNode.create(
            parent_nodes=(aggregated_base_metric_input_node, aggregated_conversions_node)
        )

    def _build_conversion_metric_output_node(
        self,
        metric_spec: MetricSpec,
        queried_linkable_specs: LinkableSpecSet,
        filter_spec_factory: WhereFilterSpecFactory,
        predicate_pushdown_state: PredicatePushdownState,
        option_set: DataflowPlanOptionSet,
    ) -> DataflowPlanNode:
        """Compute the conversion before applying any offset and output constraints."""
        metric_reference = metric_spec.reference
        metric = self._metric_lookup.get_metric(metric_reference)
        conversion_type_params = metric.type_params.conversion_type_params
        assert conversion_type_params, "A conversion metric should have type_params.conversion_type_params defined."

        # This is the filter that's defined for the conversion metric in the configs.
        metric_definition_filter_specs = filter_spec_factory.create_from_where_filter_intersection(
            filter_location=WhereFilterLocation.for_metric(metric_spec.reference),
            filter_intersection=metric.filter,
        )
        filters = self._query_helper.split_filters_by_aggregation_time_dimension_references(
            metric_reference=metric_reference, filter_specs=metric_spec.where_filter_specs
        )
        # With an offset, dates are filtered after the shift. Other filters select the opportunities, so that the
        # shifted rate has the same value as the rate without an offset.
        base_filters = (
            filters.filters_without_agg_time_dimension_references
            if metric_spec.has_time_offset
            else metric_spec.where_filter_specs
        )
        base_metric_recipe, conversion_metric_recipe = self._build_input_recipes_for_conversion_metric(
            metric_reference=metric_spec.reference,
            conversion_type_params=conversion_type_params,
            filter_spec_factory=filter_spec_factory,
            descendant_filter_specs=tuple(metric_definition_filter_specs) + base_filters,
            query_filter_specs=option_set.query_filter_specs,
            queried_linkable_specs=queried_linkable_specs,
        )
        # TODO: [custom granularity] change this to an assertion once we're sure there aren't exceptions
        if not StructuredLinkableSpecName.from_name(
            qualified_name=conversion_type_params.entity, custom_granularity_names=()
        ).is_element_name:
            logger.warning(
                LazyFormat(
                    lambda: f"Found additional annotations in type param entity name `{conversion_type_params.entity}`, which "
                    "should be a simple element name reference. This should have been blocked by model validation!"
                )
            )
        entity_spec = EntitySpec(element_name=conversion_type_params.entity, entity_links=())
        logger.debug(
            LazyFormat(
                "Building aggregated conversion node",
                metric_spec=metric_spec,
                base_metric_recipe=base_metric_recipe,
                conversion_metric_recipe=conversion_metric_recipe,
                entity_spec=entity_spec,
            )
        )

        aggregated_conversion_node = self._build_aggregated_conversion_node(
            metric_spec=metric_spec,
            base_simple_metric_recipe=base_metric_recipe,
            conversion_simple_metric_recipe=conversion_metric_recipe,
            calculation=conversion_type_params.calculation,
            option_set=option_set,
            queried_linkable_specs=queried_linkable_specs,
            predicate_pushdown_state=(
                PredicatePushdownState.with_pushdown_disabled()
                if metric_spec.has_time_offset
                else predicate_pushdown_state
            ),
            entity_spec=entity_spec,
            window=TimeWindow.create_from_dsi_time_window(conversion_type_params.window)
            if conversion_type_params.window is not None
            else None,
            constant_properties=conversion_type_params.constant_properties,
        )

        computed_node = self.build_computed_metrics_node(
            metric_spec=metric_spec,
            aggregated_node=aggregated_conversion_node,
            option_set=option_set,
            aggregated_to_elements=set(queried_linkable_specs.as_tuple),
        )
        if not metric_spec.has_time_offset:
            return computed_node

        time_specs = tuple(base_metric_recipe.queried_agg_time_dimension_specs)
        conversion_offset.validate_conversion_offset(
            metric_spec=metric_spec,
            time_specs=time_specs,
            time_range_constraint=predicate_pushdown_state.time_range_constraint,
            filters=filters,
        )
        return self._build_time_spine_join_node_for_after_aggregation(
            join_description=JoinToTimeSpineDescription(
                join_type=SqlJoinType.INNER,
                offset_window=metric_spec.offset_window,
                offset_to_grain=metric_spec.offset_to_grain,
                time_spine_filter_specs=filters.filters_with_only_agg_time_dimension_references,
            ),
            source_node=computed_node,
            queried_agg_time_dimension_specs=time_specs,
            time_range_constraint=predicate_pushdown_state.time_range_constraint,
        )

    def _build_cumulative_metric_output_node(
        self,
        metric_spec: MetricSpec,
        queried_linkable_specs: LinkableSpecSet,
        filter_spec_factory: WhereFilterSpecFactory,
        predicate_pushdown_state: PredicatePushdownState,
        option_set: DataflowPlanOptionSet,
    ) -> DataflowPlanNode:
        metric_reference = metric_spec.reference
        metric = self._metric_lookup.get_metric(metric_reference)
        if metric.type is not MetricType.CUMULATIVE:
            raise RuntimeError(
                LazyFormat("This method should have been called with a cumulative metric", metric=metric)
            )
        min_metric_time_spec = self._get_minimum_metric_time_spec_for_metric(metric_spec.reference)
        min_granularity = min_metric_time_spec.time_granularity

        queried_agg_time_dimension_specs = FrozenOrderedSet(queried_linkable_specs.time_dimension_specs).intersection(
            self._metric_lookup.get_aggregation_time_dimension_specs(
                metric_reference=metric_spec.reference,
            )
        )

        query_includes_agg_time_dimension_with_min_granularity = False
        for time_dimension_spec in queried_agg_time_dimension_specs:
            if time_dimension_spec.time_granularity == min_granularity:
                query_includes_agg_time_dimension_with_min_granularity = True
                break

        # If a cumulative metric is queried without its minimum granularity, it will need to be aggregated twice:
        # once as a normal metric, and again using a window function to narrow down to one row per granularity period.
        # In this case, add metric time at the default granularity to the linkable specs. It will be used in the order by
        # clause of the window function and later excluded from the output selections.
        requires_window_reaggregation = not (
            query_includes_agg_time_dimension_with_min_granularity or len(queried_agg_time_dimension_specs) == 0
        )
        required_linkable_specs = queried_linkable_specs
        if requires_window_reaggregation:
            required_linkable_specs = queried_linkable_specs.add_specs(time_dimension_specs=(min_metric_time_spec,))

        cumulative_grain_to_date: Optional[TimeGranularity] = None
        if (
            metric.type_params.cumulative_type_params
            and metric.type_params.cumulative_type_params.grain_to_date is not None
        ):
            cumulative_grain_to_date = error_if_not_standard_grain(
                context=f"CumulativeMetric({metric_spec.element_name}).grain_to_date",
                input_granularity=metric.type_params.cumulative_type_params.grain_to_date,
            )

        cumulative_type_params = metric.type_params.cumulative_type_params
        if cumulative_type_params is None:
            raise InvalidManifestException(
                LazyFormat(
                    "`cumulative_type_params` should be set for cumulative metrics",
                    metric=metric,
                )
            )
        cumulative_metric_input = cumulative_type_params.metric
        if cumulative_metric_input is None:
            raise InvalidManifestException(
                LazyFormat(
                    "`metric` should be set for cumulative metrics",
                    metric=metric,
                )
            )

        # This is the filter that's defined for the cumulative metric in the configs.
        metric_definition_filter_specs = filter_spec_factory.create_from_where_filter_intersection(
            filter_location=WhereFilterLocation.for_metric(metric_spec.reference),
            filter_intersection=metric.filter,
        )
        # Legacy measure filters are also normalized to this input, separate from the simple metric's own filter.
        input_metric_filter_specs = filter_spec_factory.create_from_where_filter_intersection(
            filter_location=WhereFilterLocation.for_input_metric(
                input_metric_reference=cumulative_metric_input.as_reference
            ),
            filter_intersection=cumulative_metric_input.filter,
        )
        simple_metric_input = self._manifest_object_lookup.simple_metric_name_to_input[cumulative_metric_input.name]
        simple_metric_filters = self._simple_metric_definition_filters(simple_metric_input, filter_spec_factory)

        simple_metric_recipe = self._build_simple_metric_recipe(
            query_filter_specs=option_set.query_filter_specs,
            simple_metric_input=simple_metric_input,
            queried_linkable_specs=required_linkable_specs,
            child_metric_offset_window=metric_spec.offset_window,
            child_metric_offset_to_grain=metric_spec.offset_to_grain,
            cumulative_description=CumulativeDescription(
                cumulative_window=(
                    TimeWindow.create_from_dsi_time_window(metric.type_params.cumulative_type_params.window)
                    if metric.type_params.cumulative_type_params and metric.type_params.cumulative_type_params.window
                    else None
                ),
                cumulative_grain_to_date=cumulative_grain_to_date,
            ),
            additional_filter_specs=(*metric_definition_filter_specs, *metric_spec.where_filter_specs),
            filter_spec_factory=filter_spec_factory,
        )
        aggregated_node = self._build_aggregated_simple_metric_input(
            simple_metric_recipe=simple_metric_recipe,
            cumulative_input_filters=(*simple_metric_filters, *input_metric_filter_specs),
            predicate_pushdown_state=predicate_pushdown_state,
            option_set=option_set,
        )
        aggregated_to_elements = set(required_linkable_specs.as_tuple)

        # The simple metric is computed to handle `fill_nulls_with`.
        compute_simple_metric_node = self.build_computed_metrics_node(
            metric_spec=MetricSpec.create(element_name=cumulative_metric_input.name),
            aggregated_node=aggregated_node,
            aggregated_to_elements=aggregated_to_elements,
            # Due to the way that `DataflowNodeToSqlSubqueryVisitor` works, only the outermost
            # `ComputeMetricsNode` should be built with this set.
            option_set=option_set.with_output_group_by_metric_instances(False),
        )

        compute_metrics_node = self.build_computed_metrics_node(
            metric_spec=metric_spec,
            aggregated_node=compute_simple_metric_node,
            aggregated_to_elements=aggregated_to_elements,
            option_set=option_set,
        )

        if requires_window_reaggregation:
            return WindowReaggregationNode.create(
                parent_node=compute_metrics_node,
                metric_spec=metric_spec,
                order_by_spec=min_metric_time_spec,
                partition_by_specs=queried_linkable_specs.as_tuple,
            )

        return compute_metrics_node

    def _build_simple_metric_output_node(
        self,
        metric_spec: MetricSpec,
        queried_linkable_specs: LinkableSpecSet,
        filter_spec_factory: WhereFilterSpecFactory,
        predicate_pushdown_state: PredicatePushdownState,
        option_set: DataflowPlanOptionSet,
    ) -> DataflowPlanNode:
        """Builds a node to compute a metric that is not defined from other metrics."""
        metric_reference = metric_spec.reference
        metric = self._metric_lookup.get_metric(metric_reference)
        if metric.type is not MetricType.SIMPLE:
            raise RuntimeError(LazyFormat("This method should have been called with a simple metric", metric=metric))

        simple_metric_recipe = self._build_simple_metric_recipe(
            query_filter_specs=option_set.query_filter_specs,
            simple_metric_input=self._manifest_object_lookup.simple_metric_name_to_input[metric.name],
            queried_linkable_specs=queried_linkable_specs,
            child_metric_offset_window=metric_spec.offset_window,
            child_metric_offset_to_grain=metric_spec.offset_to_grain,
            cumulative_description=None,
            filter_spec_factory=filter_spec_factory,
            additional_filter_specs=metric_spec.where_filter_specs,
        )

        aggregated_simple_metric_input_node = self.build_aggregated_simple_metric_input(
            simple_metric_recipe=simple_metric_recipe,
            predicate_pushdown_state=predicate_pushdown_state,
            option_set=option_set,
        )

        return self.build_computed_metrics_node(
            metric_spec=metric_spec,
            aggregated_node=aggregated_simple_metric_input_node,
            option_set=option_set,
            aggregated_to_elements=set(queried_linkable_specs.as_tuple),
        )

    def _build_derived_metric_output_node(
        self,
        metric_spec: MetricSpec,
        passthrough_metric_specs: OrderedSet[MetricSpec],
        queried_linkable_specs: LinkableSpecSet,
        predicate_pushdown_state: PredicatePushdownState,
        option_set: DataflowPlanOptionSet,
        input_dataflow_plan_nodes: Sequence[DataflowPlanNode],
    ) -> DataflowPlanNode:
        logger.debug(LazyFormat("Building derived metric output node", metric_spec=metric_spec))

        input_node = (
            input_dataflow_plan_nodes[0]
            if len(input_dataflow_plan_nodes) == 1
            else CombineAggregatedOutputsNode.create(input_dataflow_plan_nodes)
        )
        output_node: DataflowPlanNode = ComputeMetricsNode.create(
            parent_node=input_node,
            computed_metric_specs=[metric_spec],
            passthrough_metric_specs=tuple(passthrough_metric_specs),
            output_group_by_metric_instances=option_set.output_group_by_metric_instances,
            aggregated_to_elements=set(queried_linkable_specs.as_tuple),
        )

        # For ratio / derived metrics with time offset, apply offset join here. Constraints will be applied after the offset
        # to avoid filtering out values that will be changed.
        queried_agg_time_dimension_specs = FrozenOrderedSet(queried_linkable_specs.time_dimension_specs).intersection(
            self._metric_lookup.get_aggregation_time_dimension_specs(
                metric_reference=metric_spec.reference,
            )
        )

        if metric_spec.has_time_offset and queried_agg_time_dimension_specs:
            output_node = self._build_time_spine_join_node_for_nested_offset(
                queried_agg_time_dimension_specs=tuple(queried_agg_time_dimension_specs),
                queried_linkable_specs=queried_linkable_specs.as_tuple,
                metric_spec=metric_spec,
                time_range_constraint=predicate_pushdown_state.time_range_constraint,
                metric_source_node=output_node,
            )

        return output_node

    @mf_log_duration()
    def build_plan_for_distinct_values(
        self, query_spec: MetricFlowQuerySpec, optimizations: FrozenSet[DataflowPlanOptimization] = frozenset()
    ) -> DataflowPlan:
        """Generate a plan that would get the distinct values of a linkable instance.

        e.g. distinct listing__country_latest for bookings by listing__country_latest
        """
        option_set = DataflowPlanOptionSet(
            optimizations=frozenset(optimizations),
            output_group_by_metric_instances=False,
        )

        assert not query_spec.metric_specs, "Can't build distinct values plan with metrics."

        # Remove aliases for easier spec-matching. Will be added back in sink node.
        group_by_item_specs_without_aliases = query_spec.linkable_specs.without_aliases

        query_level_filter_specs: Sequence[WhereFilterSpec] = ()
        if len(query_spec.filter_intersection.where_filters) > 0:
            filter_spec_factory = WhereFilterSpecFactory(
                column_association_resolver=self._column_association_resolver,
                spec_resolution_lookup=query_spec.filter_spec_resolution_lookup
                or FilterSpecResolutionLookUp.empty_instance(),
                custom_grain_names=self._semantic_model_lookup.custom_granularity_names,
            )

            query_level_filter_specs = filter_spec_factory.create_from_where_filter_intersection(
                filter_location=WhereFilterLocation.for_query(metric_references=tuple()),
                filter_intersection=query_spec.filter_intersection,
            )

        required_linkable_specs = self.__get_required_linkable_specs(
            queried_linkable_specs=group_by_item_specs_without_aliases, filter_specs=query_level_filter_specs
        )
        if query_spec.time_range_constraint is not None and not required_linkable_specs.contains_metric_time:
            raise UnableToSatisfyQueryError(
                "The start and end times limit `metric_time`, but this query has no metrics and does not use "
                "`metric_time`. To limit another time dimension, add a `where` filter on it."
            )
        predicate_pushdown_state = PredicatePushdownState.create(
            time_range_constraint=query_spec.time_range_constraint,
            where_filter_specs=tuple(query_level_filter_specs),
        )
        dataflow_recipe = self._find_source_node_recipe(
            FindSourceNodeRecipeInput(
                simple_metric_input_specs=None,
                linkable_spec_set=required_linkable_specs,
                predicate_pushdown_state=predicate_pushdown_state,
                optimizations=option_set.optimizations,
            )
        )
        if not dataflow_recipe:
            raise UnableToSatisfyQueryError(f"Unable to join all items in request: {required_linkable_specs}")

        output_node = self._build_pre_aggregation_plan(
            source_node=dataflow_recipe.source_node,
            join_targets=dataflow_recipe.join_targets,
            specs_to_keep_for_aggregation=InstanceSpecSet.create_from_specs(
                group_by_item_specs_without_aliases.as_tuple
            ),
            custom_granularity_specs=required_linkable_specs.time_dimension_specs_with_custom_grain,
            where_filter_specs=query_level_filter_specs,
            time_range_constraint=query_spec.time_range_constraint,
            distinct=query_spec.apply_group_by,
        )

        if query_spec.min_max_only:
            output_node = MinMaxNode.create(parent_node=output_node)

        sink_node = self.build_sink_node(
            parent_node=output_node,
            order_by_specs=query_spec.order_by_specs,
            desired_output_metric_specs=query_spec.metric_specs,
            desired_output_group_by_item_specs=(
                query_spec.dimension_specs + query_spec.time_dimension_specs + query_spec.entity_specs
            ),
            limit=query_spec.limit,
        )
        plan = DataflowPlan(sink_nodes=[sink_node])
        return self._optimize_plan(plan=plan, option_set=option_set)

    @staticmethod
    def build_sink_node(
        parent_node: DataflowPlanNode,
        desired_output_metric_specs: Sequence[MetricSpec],
        desired_output_group_by_item_specs: Sequence[LinkableInstanceSpec],
        order_by_specs: Sequence[OrderBySpec],
        output_sql_table: Optional[SqlTable] = None,
        limit: Optional[int] = None,
    ) -> DataflowPlanNode:
        """Adds order by / limit / alias / write nodes.

        Args:
            parent_node: The parent node to use for added nodes.
            desired_output_metric_specs: The metric specs with the desired aliases. This assumes that the output
            of the parent node contains the non-aliased versions of these specs.
            desired_output_group_by_item_specs: Similar to `desired_output_metric_specs` but for group-by-item specs.
            order_by_specs: If specified, add an order-by node using these specs.
            output_sql_table: If specified, add a node that writes the output to the given table.
            limit: If specified, add a node that limits the number of rows.

        Returns: A dataflow branch that represents the parent node with the added operations to produce a sink node.
        """
        sink_node = parent_node

        if order_by_specs or limit is not None:
            sink_node = OrderByLimitNode.create(order_by_specs=list(order_by_specs), limit=limit, parent_node=sink_node)

        output_specs = tuple(desired_output_metric_specs) + tuple(desired_output_group_by_item_specs)

        if any(spec.alias is not None for spec in output_specs):
            sink_node = DataflowPlanBuilder._add_alias_node(
                sink_node, desired_output_metric_specs, desired_output_group_by_item_specs
            )

        write_result_node: DataflowPlanNode
        if not output_sql_table:
            write_result_node = WriteToResultDataTableNode.create(parent_node=sink_node)
        else:
            write_result_node = WriteToResultTableNode.create(parent_node=sink_node, output_sql_table=output_sql_table)

        return write_result_node

    @staticmethod
    def _add_alias_node(
        parent_node: DataflowPlanNode,
        desired_output_metric_specs: Sequence[MetricSpec],
        desired_output_group_by_item_specs: Sequence[LinkableInstanceSpec],
    ) -> DataflowPlanNode:
        """Add a `AliasSpecsNode` that creates aliased instances in the output.

        The desired output specs specifies the alias to use for the spec. This assumes that `parent_node` outputs
        instances that have the target specs without the alias.
        """
        # Recreate metric_specs to remove auxiliary fields that will interfere with `AliasSpecsNode`.
        desired_output_metric_specs = tuple(
            MetricSpec.create(metric_spec.element_name, alias=metric_spec.alias)
            for metric_spec in desired_output_metric_specs
        )

        # Creates changes for output specs that have an alias.
        desired_output_specs: FrozenOrderedSet[MetricSpec | LinkableInstanceSpec] = FrozenOrderedSet(
            itertools.chain(desired_output_metric_specs, desired_output_group_by_item_specs)
        )
        alias_changes: list[SpecToAlias] = []

        for desired_output_spec in desired_output_specs:
            if desired_output_spec.alias is not None:
                # Add a change from non-aliased item -> aliased item.
                input_spec = desired_output_spec.with_alias(None)
                alias_changes.append(SpecToAlias(input_spec=input_spec, output_spec=desired_output_spec))

                # It's possible to query an item with and without an alias.
                # Since `AliasSpecsNode` does not pass the query item without the alias when making an
                # alias change, add the query item without the alias as an identity operation.
                if input_spec in desired_output_specs:
                    alias_changes.append(
                        SpecToAlias(input_spec=input_spec, output_spec=input_spec),
                    )

        return AliasSpecsNode.create(parent_node, alias_changes)

    @staticmethod
    def _contains_multihop_linkables(linkable_specs: Sequence[LinkableInstanceSpec]) -> bool:
        """Returns true if any of the linkable specs requires a multi-hop join to realize."""
        return any(len(x.entity_links) > 1 for x in linkable_specs)

    def _sort_by_suitability(self, nodes: Sequence[DataflowPlanNode]) -> Sequence[DataflowPlanNode]:
        """Sort nodes by the number of linkable specs.

        The lower the number of linkable specs means less aggregation required.
        """

        def sort_function(node: DataflowPlanNode) -> int:
            data_set = self._node_data_set_resolver.get_output_data_set(node)
            return len(data_set.instance_set.spec_set.linkable_specs)

        return sorted(nodes, key=sort_function)

    def _select_source_nodes_with_simple_metric_inputs(
        self, input_specs: Set[SimpleMetricInputSpec], source_nodes: Sequence[DataflowPlanNode]
    ) -> Sequence[DataflowPlanNode]:
        nodes = []
        input_spec_set = set(input_specs)
        for source_node in source_nodes:
            input_specs_in_node = self._node_data_set_resolver.get_output_data_set(
                source_node
            ).instance_set.spec_set.simple_metric_input_specs
            if input_spec_set.intersection(set(input_specs_in_node)) == input_spec_set:
                nodes.append(source_node)
        return nodes

    def _select_source_nodes_with_linkable_specs(
        self, linkable_specs: LinkableSpecSet, source_nodes: Sequence[DataflowPlanNode]
    ) -> Sequence[DataflowPlanNode]:
        """Find source nodes with requested linkable specs and no simple-metric inputs."""
        # Use a dictionary to dedupe for consistent ordering.
        selected_nodes: Dict[DataflowPlanNode, None] = {}

        # TODO: Add support for no-metrics queries for custom grains without a join (i.e., select directly from time spine).
        linkable_specs_set = set(linkable_specs.as_tuple)
        for source_node in source_nodes:
            output_spec_set = self._node_data_set_resolver.get_output_data_set(source_node).instance_set.spec_set
            all_linkable_specs_in_node = set(output_spec_set.linkable_specs)
            requested_linkable_specs_in_node = linkable_specs_set.intersection(all_linkable_specs_in_node)
            if requested_linkable_specs_in_node:
                selected_nodes[source_node] = None

        return tuple(selected_nodes.keys())

    def _find_source_node_recipe(
        self, find_source_node_recipe_input: FindSourceNodeRecipeInput
    ) -> Optional[SourceNodeRecipe]:
        """Find the most suitable source nodes to satisfy the requested specs, as well as how to join them."""
        result = self._cache.get_find_source_node_recipe_result(find_source_node_recipe_input)
        if result is not None:
            return result.source_node_recipe
        source_node_recipe = self._find_source_node_recipe_non_cached(find_source_node_recipe_input)
        self._cache.set_find_source_node_recipe_result(
            find_source_node_recipe_input, FindSourceNodeRecipeResult(source_node_recipe)
        )
        return source_node_recipe

    def _find_source_node_recipe_non_cached(
        self, find_source_node_recipe_input: FindSourceNodeRecipeInput
    ) -> Optional[SourceNodeRecipe]:
        linkable_spec_set = find_source_node_recipe_input.linkable_spec_set
        predicate_pushdown_state = find_source_node_recipe_input.predicate_pushdown_state
        simple_metric_input_specs = find_source_node_recipe_input.simple_metric_input_specs

        candidate_nodes_for_left_side_of_join: List[DataflowPlanNode] = []
        candidate_nodes_for_right_side_of_join: List[DataflowPlanNode] = []

        # Replace any custom granularities with their base granularities. The custom granularity will be joined in
        # later, since custom granularities cannot be satisfied by source nodes. But we will need the dimension at
        # base granularity from the source node in order to join to the appropriate time spine later.
        linkable_specs_to_satisfy = linkable_spec_set.replace_custom_granularity_with_base_granularity()
        linkable_specs_to_satisfy_tuple = linkable_specs_to_satisfy.as_tuple
        if simple_metric_input_specs:
            candidate_nodes_for_right_side_of_join += self._source_node_set.source_nodes_for_metric_queries
            candidate_nodes_for_left_side_of_join += self._select_source_nodes_with_simple_metric_inputs(
                input_specs=set(simple_metric_input_specs),
                source_nodes=self._source_node_set.source_nodes_for_metric_queries,
            )
            default_join_type = SqlJoinType.LEFT_OUTER
        else:
            candidate_nodes_for_right_side_of_join += list(self._source_node_set.source_nodes_for_group_by_item_queries)
            candidate_nodes_for_left_side_of_join += list(
                self._select_source_nodes_with_linkable_specs(
                    linkable_specs=linkable_specs_to_satisfy,
                    source_nodes=self._source_node_set.source_nodes_for_group_by_item_queries,
                )
            )
            # If metric_time is requested without metrics, choose appropriate time spine node to select those values from.
            if linkable_specs_to_satisfy.metric_time_specs:
                time_spine_nodes = self._choose_time_spine_metric_time_nodes(
                    linkable_specs_to_satisfy.metric_time_specs
                )
                candidate_nodes_for_right_side_of_join += list(time_spine_nodes)
                candidate_nodes_for_left_side_of_join += list(time_spine_nodes)
            default_join_type = SqlJoinType.FULL_OUTER

        logger.debug(
            LazyFormat(
                lambda: f"Starting search with {len(candidate_nodes_for_left_side_of_join)} potential source nodes on the left "
                f"side of the join, and {len(candidate_nodes_for_right_side_of_join)} potential nodes on the right side "
                f"of the join."
            )
        )
        start_time = time.perf_counter()

        node_processor = PreJoinNodeProcessor(
            semantic_model_lookup=self._semantic_model_lookup,
            node_data_set_resolver=self._node_data_set_resolver,
        )

        if predicate_pushdown_state.has_pushdown_potential and default_join_type is not SqlJoinType.FULL_OUTER:
            # TODO: encapsulate join type and distinct values state and eventually move this to a DataflowPlanOptimizer
            # This works today because all of our subsequent join configuration operations preserve the join type
            # as-is, or else switch it to a CROSS JOIN or INNER JOIN type, both of which are safe for predicate
            # pushdown. However, there is currently no way to enforce that invariant, so we will need to move
            # to a model where we evaluate the join nodes themselves and decide on whether or not to push down
            # the predicate. This will be much more straightforward once we finish encapsulating our existing
            # time range constraint pushdown controls into this mechanism.
            candidate_nodes_for_left_side_of_join = list(
                node_processor.apply_matching_filter_predicates(
                    source_nodes=candidate_nodes_for_left_side_of_join,
                    predicate_pushdown_state=predicate_pushdown_state,
                    metric_time_dimension_reference=self._metric_time_dimension_reference,
                )
            )

        candidate_nodes_for_right_side_of_join = node_processor.remove_unnecessary_nodes(
            desired_linkable_specs=linkable_specs_to_satisfy_tuple,
            nodes=candidate_nodes_for_right_side_of_join,
            metric_time_dimension_reference=self._metric_time_dimension_reference,
            time_spine_metric_time_nodes=self._source_node_set.time_spine_metric_time_nodes_tuple,
        )
        logger.debug(
            LazyFormat(
                lambda: f"After removing unnecessary nodes, there are {len(candidate_nodes_for_right_side_of_join)} candidate "
                f"nodes for the right side of the join"
            )
        )
        # TODO: test multi-hop with custom grains
        if DataflowPlanBuilder._contains_multihop_linkables(linkable_specs_to_satisfy_tuple):
            candidate_nodes_for_right_side_of_join = list(
                node_processor.add_multi_hop_joins(
                    desired_linkable_specs=linkable_specs_to_satisfy_tuple,
                    nodes=candidate_nodes_for_right_side_of_join,
                    join_type=default_join_type,
                )
            )
            logger.debug(
                LazyFormat(
                    lambda: f"After adding multi-hop nodes, there are {len(candidate_nodes_for_right_side_of_join)} candidate "
                    f"nodes for the right side of the join:\n"
                    f"{mf_pformat(candidate_nodes_for_right_side_of_join)}"
                )
            )

        # If there are MetricGroupBys in the requested linkable specs, build source nodes to satisfy them.
        # We do this at query time instead of during usual source node generation because the number of potential
        # MetricGroupBy source nodes could be extremely large (and potentially slow).
        logger.debug(
            LazyFormat(
                lambda: f"Building source nodes for group by metrics: {linkable_specs_to_satisfy.group_by_metric_specs}"
            )
        )
        for group_by_metric_spec in linkable_specs_to_satisfy.group_by_metric_specs:
            query_output_node = self._build_query_output_node(
                query_spec=self._source_node_builder.build_source_node_inputs_for_group_by_metric(group_by_metric_spec),
                option_set=DataflowPlanOptionSet(
                    optimizations=find_source_node_recipe_input.optimizations,
                    output_group_by_metric_instances=True,
                ),
            )
            logger.debug(
                LazyFormat(
                    "Generated output node for group-by metric",
                    group_by_metric_spec=group_by_metric_spec,
                    query_output_node=lambda: query_output_node.structure_text(),
                )
            )

            candidate_nodes_for_right_side_of_join.append(query_output_node)

        logger.debug(LazyFormat(lambda: f"Processing nodes took: {time.perf_counter()-start_time:.2f}s"))

        node_evaluator = NodeEvaluatorForLinkableInstances(
            semantic_model_lookup=self._semantic_model_lookup,
            nodes_available_for_joins=self._sort_by_suitability(candidate_nodes_for_right_side_of_join),
            node_data_set_resolver=self._node_data_set_resolver,
            time_spine_metric_time_nodes=self._source_node_set.time_spine_metric_time_nodes_tuple,
        )

        # Dict from the node that contains the source node to the evaluation results.
        node_to_evaluation: Dict[DataflowPlanNode, LinkableInstanceSatisfiabilityEvaluation] = {}

        for node in self._sort_by_suitability(candidate_nodes_for_left_side_of_join):
            data_set = self._node_data_set_resolver.get_output_data_set(node)

            if simple_metric_input_specs:
                missing_specs = [
                    spec
                    for spec in simple_metric_input_specs
                    if spec not in data_set.instance_set.spec_set.simple_metric_input_specs
                ]
                if missing_specs:
                    logger.debug(
                        LazyFormat(
                            "Skipping evaluation of the node since it does not have all input specs",
                            node=lambda: node.structure_text(),
                            missing_specs=missing_specs,
                        )
                    )
                    continue

            logger.debug(
                LazyFormat(
                    lambda: f"Evaluating candidate node for the left side of the join:\n{mf_indent(mf_pformat(node.structure_text()))}"
                )
            )

            start_time = time.perf_counter()
            evaluation = node_evaluator.evaluate_node(
                left_node=node,
                required_linkable_specs=list(linkable_specs_to_satisfy_tuple),
                default_join_type=default_join_type,
            )
            logger.debug(LazyFormat(lambda: f"Evaluation of {node} took {time.perf_counter() - start_time:.2f}s"))

            logger.debug(
                LazyFormat(
                    lambda: "Evaluation for source node:"
                    + mf_indent(f"\nnode:\n{mf_indent(node.structure_text())}")
                    + mf_indent(f"\nevaluation:\n{mf_indent(mf_pformat(evaluation))}")
                )
            )

            if len(evaluation.unjoinable_linkable_specs) > 0:
                logger.debug(
                    LazyFormat(
                        lambda: f"Skipping {node.node_id} since it contains un-joinable specs: "
                        f"{evaluation.unjoinable_linkable_specs}"
                    )
                )
                continue

            num_joins_required = len(evaluation.join_recipes)
            logger.debug(
                LazyFormat(
                    lambda: f"Found candidate with node ID '{node.node_id}' with {num_joins_required} joins required."
                )
            )

            node_to_evaluation[node] = evaluation

            # Since are evaluating nodes with the lowest cost first, if we find one without requiring any joins, then
            # this is going to be the lowest cost solution.
            if len(evaluation.join_recipes) == 0:
                logger.debug(
                    LazyFormat(lambda: "Not evaluating other nodes since we found one that doesn't require joins")
                )
                break

        logger.debug(LazyFormat(lambda: f"Found {len(node_to_evaluation)} candidate source nodes."))

        if len(node_to_evaluation) > 0:
            # Find evaluation with lowest number of joins.
            node_with_lowest_cost_plan = min(
                node_to_evaluation, key=lambda node: len(node_to_evaluation[node].join_recipes)
            )
            evaluation = node_to_evaluation[node_with_lowest_cost_plan]

            logger.debug(
                LazyFormat(
                    lambda: "Lowest cost plan is:"
                    + mf_indent(f"\nnode:\n{mf_indent(node_with_lowest_cost_plan.structure_text())}")
                    + mf_indent(f"\nevaluation:\n{mf_indent(mf_pformat(evaluation))}")
                    + mf_indent(f"\njoins: {len(node_to_evaluation[node_with_lowest_cost_plan].join_recipes)}")
                )
            )

            # Nodes containing the linkable instances will be joined to the source node, so these
            # entities will need to be present in the source node.
            required_local_entity_specs = tuple(
                EntitySpec.create_from_reference(x.join_on_entity) for x in evaluation.join_recipes if x.join_on_entity
            )
            # Same thing with partitions.
            required_local_dimension_specs = tuple(
                y.start_node_dimension_spec for x in evaluation.join_recipes for y in x.join_on_partition_dimensions
            )
            required_local_time_dimension_specs = tuple(
                y.start_node_time_dimension_spec
                for x in evaluation.join_recipes
                for y in x.join_on_partition_time_dimensions
            )
            return SourceNodeRecipe(
                source_node=node_with_lowest_cost_plan,
                required_local_linkable_specs=LinkableSpecSet.create_from_specs(
                    evaluation.local_linkable_specs
                    + required_local_entity_specs
                    + required_local_dimension_specs
                    + required_local_time_dimension_specs
                ),
                join_linkable_instances_recipes=node_to_evaluation[node_with_lowest_cost_plan].join_recipes,
                all_linkable_specs_required_for_source_nodes=linkable_specs_to_satisfy,
            )

        logger.error(LazyFormat(lambda: "No recipe could be constructed."))
        return None

    def build_computed_metrics_node(
        self,
        metric_spec: MetricSpec,
        aggregated_node: Union[AggregateSimpleMetricInputsNode, DataflowPlanNode],
        aggregated_to_elements: Set[LinkableInstanceSpec],
        option_set: DataflowPlanOptionSet,
    ) -> ComputeMetricsNode:
        """Builds a ComputeMetricsNode from aggregated inputs."""
        return ComputeMetricsNode.create(
            parent_node=aggregated_node,
            computed_metric_specs=[metric_spec],
            passthrough_metric_specs=(),
            output_group_by_metric_instances=option_set.output_group_by_metric_instances,
            aggregated_to_elements=aggregated_to_elements,
        )

    def _build_input_recipes_for_conversion_metric(
        self,
        metric_reference: MetricReference,
        conversion_type_params: ConversionTypeParams,
        filter_spec_factory: WhereFilterSpecFactory,
        descendant_filter_specs: Sequence[WhereFilterSpec],
        query_filter_specs: Sequence[WhereFilterSpec],
        queried_linkable_specs: LinkableSpecSet,
    ) -> Tuple[SimpleMetricRecipe, SimpleMetricRecipe]:
        """Return base / conversion recipes for computing a conversion metric."""
        metric = self._metric_lookup.get_metric(metric_reference)
        if metric.type is not MetricType.CONVERSION:
            raise ValueError("This should only be called for conversion metrics.")

        assert conversion_type_params.base_metric is not None, "A conversion metric must have a base metric."
        assert (
            conversion_type_params.conversion_metric is not None
        ), "A conversion metric must have a conversion metric."

        if conversion_type_params.base_metric.name == conversion_type_params.conversion_metric.name:
            raise InvalidManifestException("A conversion metric requires distinct base and conversion inputs.")

        # Query and parent metric filters describe opportunities. Each input also has its own
        # reference filter, in addition to the definition filter handled by _build_simple_metric_recipe.
        base_simple_metric_recipe, conversion_simple_metric_recipe = [
            self._build_simple_metric_recipe(
                filter_spec_factory=filter_spec_factory,
                simple_metric_input=self._manifest_object_lookup.simple_metric_name_to_input[input_metric.name],
                cumulative_description=None,
                queried_linkable_specs=queried_linkable_specs,
                child_metric_offset_window=None,
                child_metric_offset_to_grain=None,
                query_filter_specs=query_filter_specs,
                additional_filter_specs=tuple(inherited_filters)
                + tuple(
                    filter_spec_factory.create_from_where_filter_intersection(
                        filter_location=WhereFilterLocation.for_input_metric(input_metric.as_reference),
                        filter_intersection=input_metric.filter,
                    )
                ),
            )
            for input_metric, inherited_filters in (
                (conversion_type_params.base_metric, descendant_filter_specs),
                (conversion_type_params.conversion_metric, ()),
            )
        ]

        return base_simple_metric_recipe, conversion_simple_metric_recipe

    @staticmethod
    def _simple_metric_definition_filters(
        simple_metric_input: SimpleMetricInput, filter_spec_factory: WhereFilterSpecFactory
    ) -> Sequence[WhereFilterSpec]:
        return filter_spec_factory.create_from_where_filter_intersection(
            filter_location=WhereFilterLocation.for_metric(simple_metric_input.metric_reference),
            filter_intersection=simple_metric_input.filter,
        )

    def _build_simple_metric_recipe(
        self,
        simple_metric_input: SimpleMetricInput,
        queried_linkable_specs: LinkableSpecSet,
        child_metric_offset_window: Optional[TimeWindow],
        child_metric_offset_to_grain: Optional[TimeGranularity],
        cumulative_description: Optional[CumulativeDescription],
        filter_spec_factory: WhereFilterSpecFactory,
        additional_filter_specs: Sequence[WhereFilterSpec],
        query_filter_specs: Sequence[WhereFilterSpec],
    ) -> SimpleMetricRecipe:
        """Return the recipe required to compute the simple metric with modifications as specified by args.

        "child" refers to the derived metric that uses the metric specified by metric_reference in the definition.
        descendant_filter_specs includes all filter specs required to compute the metric in the query. This includes the
        filters in the query and any filter in the definition of metrics in between.
        """
        agg_time_dimension_specs = self._metric_lookup.get_aggregation_time_dimension_specs(
            metric_reference=MetricReference(simple_metric_input.name),
        )
        queried_agg_time_dimension_specs = FrozenOrderedSet(queried_linkable_specs.time_dimension_specs).intersection(
            agg_time_dimension_specs
        )

        # Cumulative inputs apply their own filters to transactions before the balance dates are generated.
        metric_defined_filter_specs = (
            self._simple_metric_definition_filters(simple_metric_input, filter_spec_factory)
            if cumulative_description is None
            else ()
        )

        metric_filter_split = self._query_helper.split_filters_by_aggregation_time_dimension_references(
            metric_reference=simple_metric_input.metric_reference,
            filter_specs=metric_defined_filter_specs,
        )

        # Filters in `additional_filter_specs` are handled differently in join-to-time-spine case.
        additional_filter_split = self._query_helper.split_filters_by_aggregation_time_dimension_references(
            metric_reference=simple_metric_input.metric_reference,
            filter_specs=additional_filter_specs,
        )

        filters_with_only_agg_time_dimension_references = FrozenOrderedSet(
            itertools.chain(
                metric_filter_split.filters_with_only_agg_time_dimension_references,
                additional_filter_split.filters_with_only_agg_time_dimension_references,
            )
        )

        # Defaults in the case where there is no time offset or time-spine join.
        pre_aggregation_filter_specs = tuple(
            itertools.chain(
                metric_defined_filter_specs,
                additional_filter_specs,
            )
        )
        deferred_filter_specs: tuple[WhereFilterSpec, ...] = ()

        before_aggregation_time_spine_join_description = None
        after_aggregation_time_spine_join_description = None

        # Handle time offset case.
        if child_metric_offset_window is not None or child_metric_offset_to_grain is not None:
            time_spine_filters = tuple(filters_with_only_agg_time_dimension_references)
            # A day can subdivide a shifted month even when the same predicate
            # also references a fact dimension. Only aggregation dates affect the join.
            filter_time_specs = tuple(
                spec
                for predicate in pre_aggregation_filter_specs
                for spec in predicate.linkable_spec_set.time_dimension_specs
                if spec in agg_time_dimension_specs
            )

            # Since filters referencing only aggregation time dimensions are applied to the time spine,
            # those don't need to be added pre-aggregation since the filtered time-spine + inner join
            # effectively applies the filters.
            mixed_filters = (
                *metric_filter_split.filters_with_mixed_references,
                *additional_filter_split.filters_with_mixed_references,
            )
            pre_aggregation_filter_specs = (
                *metric_filter_split.filters_without_agg_time_dimension_references,
                *additional_filter_split.filters_without_agg_time_dimension_references,
                *mixed_filters,
            )

            if child_metric_offset_window is not None:
                offset_grain_name = child_metric_offset_window.granularity
                if ExpandedTimeGranularity.is_standard_granularity_name(offset_grain_name):
                    offset_grain = ExpandedTimeGranularity.from_time_granularity(TimeGranularity(offset_grain_name))
                else:
                    offset_grain = ExpandedTimeGranularity(
                        name=offset_grain_name,
                        base_granularity=self._get_base_grain_for_custom_grain(offset_grain_name),
                    )
            else:
                assert (
                    child_metric_offset_to_grain is not None
                ), "Offset to grain must be specified if no offset window is specified."
                offset_grain = ExpandedTimeGranularity.from_time_granularity(child_metric_offset_to_grain)

            # Determine the smallest queried agg time dimension grain (this is the grain we'll aggregate to)
            if len(queried_agg_time_dimension_specs) == 0:
                raise ValueError(
                    LazyFormat(
                        "No agg_time_dimension requested in offset metric query. This should have been validated earlier.",
                        simple_metric_input=simple_metric_input,
                        queried_linkable_specs=queried_linkable_specs,
                    )
                )
            smallest_queried_agg_time_grain = self._sort_by_base_granularity(queried_agg_time_dimension_specs)[
                0
            ].time_granularity

            join_grain = self._query_helper.offset_join_grain(
                queried_agg_time_dimension_specs,
                (offset_grain.base_granularity,),
                filter_time_specs if child_metric_offset_window else (),
            )
            join_to_time_spine_description = JoinToTimeSpineDescription(
                join_type=SqlJoinType.INNER,
                offset_window=child_metric_offset_window,
                offset_to_grain=child_metric_offset_to_grain,
                time_spine_filter_specs=time_spine_filters,
            )
            if (
                smallest_queried_agg_time_grain
                # We can't know if the custom grain, once aggregated, will be larger or smaller than the offset grain.
                and not smallest_queried_agg_time_grain.is_custom_granularity
                # Custom offset windows have special logic handled later.
                and not offset_grain.is_custom_granularity
                and join_grain is not None
                # A mixed predicate needs the shifted date while fact dimensions
                # are still available, even if it filters the displayed month.
                and not (child_metric_offset_window and mixed_filters)
                # Special case: WEEK does not roll up to the larger granularities cleanly, so we can't apply WEEK
                # aggregation before offset_to_grain join.
                and not (
                    smallest_queried_agg_time_grain.base_granularity is TimeGranularity.WEEK
                    and child_metric_offset_to_grain
                )
            ):
                after_aggregation_time_spine_join_description = join_to_time_spine_description
            else:
                before_aggregation_time_spine_join_description = join_to_time_spine_description

            # The below update to `deferred_filter_specs` reproduces a bug where filters are re-applied for time-offset
            # joins. Since time-offset joins use an inner join, new rows cannot be produced by the join and filters
            # do not need to be reapplied. The below will be removed in the bug fix PR.

            deferred_filter_specs = tuple(
                filter_spec
                for filter_spec in itertools.chain(
                    additional_filter_split.filters_without_agg_time_dimension_references,
                    additional_filter_split.filters_with_mixed_references,
                )
                if set(filter_spec.linkable_specs).issubset(queried_linkable_specs)
            )

        # Handle case without `join_to_timespine` set.
        if not (simple_metric_input.join_to_timespine and (len(queried_agg_time_dimension_specs) > 0)):
            return SimpleMetricRecipe(
                simple_metric_input=simple_metric_input,
                cumulative_description=cumulative_description,
                before_aggregation_time_spine_join_description=before_aggregation_time_spine_join_description,
                after_aggregation_time_spine_join_description=after_aggregation_time_spine_join_description,
                pre_aggregation_filter_specs=pre_aggregation_filter_specs,
                queried_linkable_specs=queried_linkable_specs,
                queried_agg_time_dimension_specs=queried_agg_time_dimension_specs.as_frozen(),
                deferred_filter_specs=deferred_filter_specs,
            )

        # Handle case with `join_to_timespine` set.

        # Comments below copied from prior implementation.
        # * Simple metrics configured to join to time spine will join to time spine after aggregation using
        #   LEFT OUTER JOIN.
        # * If there's no agg_time_dimension in the query, skip time spine join since all time will be aggregated.
        # * If we already need to join to time spine after aggregation due to offset, and the simple metric is also
        #   configured to join to time spine, update to use LEFT OUTER JOIN.

        if after_aggregation_time_spine_join_description is not None:
            after_aggregation_time_spine_join_description = JoinToTimeSpineDescription(
                join_type=SqlJoinType.LEFT_OUTER,
                offset_window=after_aggregation_time_spine_join_description.offset_window,
                offset_to_grain=after_aggregation_time_spine_join_description.offset_to_grain,
                time_spine_filter_specs=tuple(filters_with_only_agg_time_dimension_references),
            )
        else:
            after_aggregation_time_spine_join_description = JoinToTimeSpineDescription(
                join_type=SqlJoinType.LEFT_OUTER,
                offset_window=None,
                offset_to_grain=None,
                time_spine_filter_specs=tuple(filters_with_only_agg_time_dimension_references),
            )

        # Grouped dimensions can become NULL on filled rows, including after an offset.
        deferred_filter_specs = tuple(
            predicate
            for predicate in additional_filter_split.filters_without_agg_time_dimension_references
            if set(predicate.linkable_specs).issubset(queried_linkable_specs)
        )
        # Recheck fully grouped predicates regardless of origin. Only unshifted query
        # predicates may require additional calendar columns after aggregation.
        uses_offset = child_metric_offset_window is not None or child_metric_offset_to_grain is not None
        deferred_filter_specs += tuple(
            predicate
            for predicate in additional_filter_split.filters_with_mixed_references
            if set(predicate.linkable_specs).issubset(queried_linkable_specs)
            or (not uses_offset and predicate in query_filter_specs)
        )

        return SimpleMetricRecipe(
            simple_metric_input=simple_metric_input,
            cumulative_description=cumulative_description,
            before_aggregation_time_spine_join_description=before_aggregation_time_spine_join_description,
            after_aggregation_time_spine_join_description=after_aggregation_time_spine_join_description,
            pre_aggregation_filter_specs=pre_aggregation_filter_specs,
            queried_linkable_specs=queried_linkable_specs,
            queried_agg_time_dimension_specs=queried_agg_time_dimension_specs.as_frozen(),
            deferred_filter_specs=deferred_filter_specs,
        )

    def _build_input_metric_specs_for_derived_metric(
        self,
        metric_reference: MetricReference,
        filter_spec_factory: WhereFilterSpecFactory,
    ) -> Sequence[MetricSpec]:
        """Return the metric specs referenced by the metric. Current use case is for derived metrics."""
        metric = self._metric_lookup.get_metric(metric_reference)
        input_metric_specs: List[MetricSpec] = []

        for input_metric in metric.input_metrics:
            where_filter_specs = tuple(
                filter_spec_factory.create_from_where_filter_intersection(
                    filter_location=WhereFilterLocation.for_input_metric(
                        input_metric_reference=input_metric.as_reference
                    ),
                    filter_intersection=input_metric.filter,
                )
            )

            input_metric_offset_to_grain: Optional[TimeGranularity] = None
            if input_metric.offset_to_grain is not None:
                input_metric_offset_to_grain = error_if_not_standard_grain(
                    context=f"Metric({metric.name}).InputMetric({input_metric.name}).offset_to_grain",
                    input_granularity=input_metric.offset_to_grain,
                )

            spec = MetricSpec.create(
                element_name=input_metric.name,
                where_filter_specs=where_filter_specs,
                alias=input_metric.alias,
                offset_window=(
                    TimeWindow(
                        count=input_metric.offset_window.count,
                        granularity=input_metric.offset_window.granularity,
                    )
                    if input_metric.offset_window
                    else None
                ),
                offset_to_grain=input_metric_offset_to_grain,
            )
            input_metric_specs.append(spec)
        return tuple(input_metric_specs)

    def build_aggregated_simple_metric_input(
        self,
        simple_metric_recipe: SimpleMetricRecipe,
        predicate_pushdown_state: PredicatePushdownState,
        option_set: DataflowPlanOptionSet,
        source_node_recipe: Optional[SourceNodeRecipe] = None,
    ) -> DataflowPlanNode:
        """Returns a node where the simple-metric inputs are aggregated by the linkable specs and filtered.

        This might be a node representing a single aggregation over one semantic model, or a node representing
        a composite set of aggregations originating from multiple semantic models, and joined into a single
        aggregated set.
        """
        return self._build_aggregated_simple_metric_input(
            simple_metric_recipe=simple_metric_recipe,
            predicate_pushdown_state=predicate_pushdown_state,
            option_set=option_set,
            source_node_recipe=source_node_recipe,
        )

    def __get_required_linkable_specs(
        self,
        queried_linkable_specs: LinkableSpecSet,
        filter_specs: Sequence[WhereFilterSpec],
        spec_properties: Optional[SimpleMetricInputSpecProperties] = None,
    ) -> LinkableSpecSet:
        """Get all required linkable specs for this query, including extraneous linkable specs.

        Extraneous linkable specs are specs that are used in this phase that should not show up in the final result
        unless it was already a requested spec in the query, e.g., a linkable spec used in where constraint is extraneous.
        """
        linkable_spec_sets_to_merge: List[LinkableSpecSet] = []
        for filter_spec in filter_specs:
            linkable_spec_sets_to_merge.append(LinkableSpecSet.create_from_specs(filter_spec.linkable_specs))

        if spec_properties is not None:
            non_additive_dimension_spec = spec_properties.non_additive_dimension_spec if spec_properties else None
            if non_additive_dimension_spec is not None:
                agg_time_dimension_grain = spec_properties.agg_time_dimension_grain
                linkable_spec_sets_to_merge.append(
                    LinkableSpecSet.create_from_specs(
                        non_additive_dimension_spec.linkable_specs(agg_time_dimension_grain)
                    )
                )

        extraneous_linkable_specs = LinkableSpecSet.merge_iterable(linkable_spec_sets_to_merge).dedupe()
        required_linkable_specs = queried_linkable_specs.merge(extraneous_linkable_specs).dedupe()

        # Custom grains require joining to their base grain, so add base grain to extraneous specs.
        if required_linkable_specs.time_dimension_specs_with_custom_grain:
            base_grain_set = LinkableSpecSet.create_from_specs(
                [spec.with_base_grain() for spec in required_linkable_specs.time_dimension_specs_with_custom_grain]
            )
            extraneous_linkable_specs = extraneous_linkable_specs.merge(base_grain_set).dedupe()
            required_linkable_specs = required_linkable_specs.merge(extraneous_linkable_specs).dedupe()

        return required_linkable_specs

    def _build_time_spine_join_node_for_after_aggregation(
        self,
        join_description: JoinToTimeSpineDescription,
        source_node: DataflowPlanNode,
        queried_agg_time_dimension_specs: Sequence[TimeDimensionSpec],
        time_range_constraint: Optional[TimeRangeConstraint],
        filter_time_specs: Sequence[TimeDimensionSpec] = (),
        split_weeks: bool = False,
    ) -> DataflowPlanNode:
        """Build a node that joins the time spine to the aggregated input for the given simple metric.

        Args:
            join_description: Describes how to join the time spine.
            source_node: The node that has the aggregated input for the metric.
            queried_agg_time_dimension_specs: The group-by-item specs in the query that are aggregation time dimensions
            for the metric.
            filter_time_specs: Calendar columns referenced by the post-join filter.
            split_weeks: Whether facts within a week can belong to different calendar periods.
            time_range_constraint: The time range that should be filtered.

        Returns: A sub-DAG with the time-spine join and appropriate filters.
        """
        join_spec = self._sort_by_base_granularity(queried_agg_time_dimension_specs)[0]
        # Bound separate and mixed calendar predicates on the same physical dates.
        # A projected day can already serve as the range key unless additional
        # dates survive the join and could take its place.
        hidden_dates = tuple(spec for spec in filter_time_specs if spec not in queried_agg_time_dimension_specs)
        constrain_physical_time = (
            not join_description.uses_offset
            and bool(filter_time_specs or join_description.time_spine_filter_specs)
            and (
                bool(hidden_dates)
                or not join_spec.is_metric_time
                or join_spec.has_custom_grain
                or join_spec.base_granularity_sort_key > TimeGranularity.DAY.to_int()
            )
        )
        time_spine_node = self._build_time_spine_node(
            queried_time_spine_specs=(*queried_agg_time_dimension_specs, *hidden_dates),
            constrain_physical_time=constrain_physical_time,
            split_weeks=split_weeks,
            time_range_constraint=time_range_constraint,
            where_filter_specs=join_description.time_spine_filter_specs,
            join_on_time_dimension_spec=join_spec,
        )
        output_node: DataflowPlanNode = JoinToTimeSpineNode.create(
            metric_source_node=source_node,
            time_spine_node=time_spine_node,
            requested_agg_time_dimension_specs=queried_agg_time_dimension_specs,
            filter_time_dimension_specs=hidden_dates,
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
        if time_range_constraint and not constrain_physical_time and DataSet.is_time_constraint_spec(join_spec):
            output_node = ConstrainTimeRangeNode.create(
                parent_node=output_node, time_range_constraint=time_range_constraint
            )
        return output_node

    def _build_time_spine_join_node_for_nested_offset(
        self,
        queried_agg_time_dimension_specs: Tuple[TimeDimensionSpec, ...],
        queried_linkable_specs: Tuple[LinkableInstanceSpec, ...],
        metric_spec: MetricSpec,
        time_range_constraint: Optional[TimeRangeConstraint],
        metric_source_node: DataflowPlanNode,
    ) -> DataflowPlanNode:
        # TODO: nested custom offset window plans
        join_spec = self._sort_by_base_granularity(queried_agg_time_dimension_specs)[0]
        time_spine_node = self._build_time_spine_node(
            queried_time_spine_specs=queried_agg_time_dimension_specs,
            custom_offset_window=metric_spec.custom_offset_window,
            join_on_time_dimension_spec=join_spec,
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

        # TODO: fix bug here where filter specs are being included in when aggregating.
        if len(metric_spec.where_filter_specs) > 0 or time_range_constraint:
            where_filter_specs = metric_spec.where_filter_specs
            if len(where_filter_specs) > 0:
                output_node = WhereFilterNode.create(parent_node=output_node, filter_specs=where_filter_specs)
            if time_range_constraint:
                output_node = ConstrainTimeRangeNode.create(
                    parent_node=output_node, time_range_constraint=time_range_constraint
                )
            # SelectorNode will be needed if there are where filter specs that were not selected in the group by.
            specs_to_keep_for_aggregation = None
            specs_in_filters = set(
                linkable_spec for filter_spec in where_filter_specs for linkable_spec in filter_spec.linkable_specs
            )
            if not specs_in_filters.issubset(queried_linkable_specs):
                specs_to_keep_for_aggregation = InstanceSpecSet(metric_specs=(metric_spec,)).merge(
                    InstanceSpecSet.create_from_specs(queried_linkable_specs)
                )
            if specs_to_keep_for_aggregation:
                output_node = SelectorNode.create(parent_node=output_node, include_specs=specs_to_keep_for_aggregation)
        return output_node

    def _build_time_spine_join_node_for_before_aggregation(
        self,
        join_description: JoinToTimeSpineDescription,
        spec_properties: SimpleMetricInputSpecProperties,
        queried_agg_time_dimension_specs: Sequence[TimeDimensionSpec],
        metric_source_node: DataflowPlanNode,
        use_offset_custom_granularity_node: bool,
        alignment: OffsetInputAlignment,
        time_range_constraint: Optional[TimeRangeConstraint],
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
        join_spec_grain = (
            self._get_base_grain_for_custom_grain(join_description.custom_offset_window.granularity)
            if join_description.custom_offset_window
            else alignment.join_grain or spec_properties.agg_time_dimension_grain
        )
        join_on_time_dimension_spec = self._determine_time_spine_join_spec(
            join_spec_grain=join_spec_grain,
            required_time_spine_specs=required_time_spine_specs,
        )

        # Mixed predicates run after the join and need the shifted output dates.
        # The join already projects its anchor.
        required_time_spine_specs = (
            *required_time_spine_specs,
            *(spec for spec in alignment.filter_time_specs if spec != join_on_time_dimension_spec),
        )
        time_spine_node = self._build_time_spine_node(
            queried_time_spine_specs=required_time_spine_specs,
            custom_offset_window=join_description.custom_offset_window,
            time_range_constraint=time_range_constraint,
            where_filter_specs=join_description.time_spine_filter_specs,
            join_on_time_dimension_spec=join_on_time_dimension_spec,
            use_offset_custom_granularity_node=use_offset_custom_granularity_node,
        )
        return JoinToTimeSpineNode.create(
            metric_source_node=metric_source_node,
            time_spine_node=time_spine_node,
            requested_agg_time_dimension_specs=required_time_spine_specs,
            join_on_time_dimension_specs=(join_on_time_dimension_spec,),
            standard_offset_window=join_description.standard_offset_window,
            offset_to_grain=join_description.offset_to_grain,
            shift_fact_date=alignment.shift_fact_date,
            join_type=join_description.join_type,
        )

    def _closing_time_spec(
        self,
        simple_metric_input: SimpleMetricInput,
        time_filter_specs: Sequence[WhereFilterSpec],
        time_range_constraint: Optional[TimeRangeConstraint],
    ) -> TimeDimensionSpec:
        """Return the `metric_time` spec that can locate the end of the period selected by the filters and range.

        A month filter ends on the last day of that month, so this is by day unless a finer grain is requested.
        """
        aggregation_time_specs = self._metric_lookup.get_aggregation_time_dimension_specs(
            metric_reference=simple_metric_input.metric_reference
        )
        grains = [TimeGranularity.DAY]
        grains.extend(
            spec.base_granularity
            for filter_spec in time_filter_specs
            for spec in filter_spec.linkable_spec_set.time_dimension_specs
            if spec in aggregation_time_specs and spec.base_granularity is not None
        )
        # The query parser widens bounds to whole days unless the metric defaults to a finer grain, e.g. 05:00 to 07:00.
        if time_range_constraint is not None and any(
            bound.time() != datetime.time.min
            for bound in (time_range_constraint.start_time, time_range_constraint.end_time)
        ):
            grains.append(simple_metric_input.agg_time_dimension_grain)
        grain = max(simple_metric_input.agg_time_dimension_grain, min(grains))
        return DataSet.metric_time_dimension_spec(ExpandedTimeGranularity.from_time_granularity(grain))

    def _get_base_grain_for_custom_grain(self, custom_grain: str) -> TimeGranularity:
        """Return the base grain for the custom grain."""
        if custom_grain not in self._semantic_model_lookup.custom_granularities:
            raise ValueError(LazyFormat("Custom grain not found in semantic model.", custom_grain=custom_grain))
        return self._semantic_model_lookup.custom_granularities[custom_grain].base_granularity

    def _build_aggregated_simple_metric_input(
        self,
        simple_metric_recipe: SimpleMetricRecipe,
        predicate_pushdown_state: PredicatePushdownState,
        option_set: DataflowPlanOptionSet,
        source_node_recipe: Optional[SourceNodeRecipe] = None,
        cumulative_input_filters: Sequence[WhereFilterSpec] = (),
    ) -> DataflowPlanNode:
        logger.debug(
            LazyFormat(
                "Building aggregate node",
                simple_metric_recipe=simple_metric_recipe,
            )
        )

        cumulative = simple_metric_recipe.cumulative_description is not None
        cumulative_window = (
            simple_metric_recipe.cumulative_description.cumulative_window
            if simple_metric_recipe.cumulative_description is not None
            else None
        )
        cumulative_grain_to_date = (
            simple_metric_recipe.cumulative_description.cumulative_grain_to_date
            if simple_metric_recipe.cumulative_description
            else None
        )

        simple_metric_input = simple_metric_recipe.simple_metric_input
        simple_metric_input_spec = SimpleMetricInputSpec(
            element_name=simple_metric_input.name,
        )
        spec_properties = SimpleMetricInputSpecProperties.create_from_simple_metric_inputs((simple_metric_input,))

        queried_linkable_specs = simple_metric_recipe.queried_linkable_specs

        # Without a time group, a time filter or range can select many running totals, e.g. for January 2 and January 3.
        # Adding them would count earlier facts repeatedly, so return the running total at the last selected time.
        closing_time_spec: Optional[TimeDimensionSpec] = None
        pre_aggregation_filter_specs = simple_metric_recipe.pre_aggregation_filter_specs
        filter_specs_after_closing: Sequence[WhereFilterSpec] = ()
        if cumulative and not simple_metric_recipe.queried_agg_time_dimension_specs:
            filter_split = self._query_helper.split_filters_by_aggregation_time_dimension_references(
                metric_reference=simple_metric_input.metric_reference, filter_specs=pre_aggregation_filter_specs
            )
            time_filter_specs = (
                filter_split.filters_with_only_agg_time_dimension_references
                + filter_split.filters_with_mixed_references
            )
            if time_filter_specs or predicate_pushdown_state.time_range_constraint is not None:
                closing_time_spec = self._closing_time_spec(
                    simple_metric_input=simple_metric_input,
                    time_filter_specs=time_filter_specs,
                    time_range_constraint=predicate_pushdown_state.time_range_constraint,
                )
                pre_aggregation_filter_specs = time_filter_specs
                filter_specs_after_closing = filter_split.filters_without_agg_time_dimension_references

        # Adjust the time constraint for cumulative metrics. If there is a closing time, the range limits the times to
        # choose from in the `JoinOverTimeRangeNode`, and all earlier facts are needed.
        cumulative_metric_adjusted_time_constraint: Optional[TimeRangeConstraint] = None
        if cumulative and closing_time_spec is None and predicate_pushdown_state.time_range_constraint is not None:
            logger.debug(
                LazyFormat(
                    lambda: f"Time range constraint before adjustment is {predicate_pushdown_state.time_range_constraint}"
                )
            )
            granularity: Optional[TimeGranularity] = None
            count = 0
            if cumulative_window is not None:
                granularity = error_if_not_standard_grain(
                    context="CumulativeMetric.window.granularity", input_granularity=cumulative_window.granularity
                )
                count = cumulative_window.count
            elif cumulative_grain_to_date is not None:
                count = 1
                granularity = cumulative_grain_to_date

            assert predicate_pushdown_state.time_range_constraint is not None
            cumulative_metric_adjusted_time_constraint = (
                self._time_period_adjuster.expand_time_constraint_for_cumulative_metric(
                    predicate_pushdown_state.time_range_constraint, granularity, count
                )
            )
            logger.debug(
                LazyFormat(lambda: f"Adjusted time range constraint to: {cumulative_metric_adjusted_time_constraint}")
            )

        required_linkable_specs = self.__get_required_linkable_specs(
            queried_linkable_specs=queried_linkable_specs,
            filter_specs=simple_metric_recipe.combined_filter_specs,
            spec_properties=spec_properties,
        )
        if closing_time_spec is not None:
            required_linkable_specs = required_linkable_specs.add_specs(
                time_dimension_specs=(closing_time_spec,)
            ).dedupe()

        before_aggregation_time_spine_join_description = (
            simple_metric_recipe.before_aggregation_time_spine_join_description
        )
        after_aggregation_time_spine_join_description = (
            simple_metric_recipe.after_aggregation_time_spine_join_description
        )
        uses_offset = (
            before_aggregation_time_spine_join_description
            and before_aggregation_time_spine_join_description.uses_offset
        ) or (
            after_aggregation_time_spine_join_description and after_aggregation_time_spine_join_description.uses_offset
        )

        # Dates used only in input filters must not participate in balance or offset joins.
        source_linkable_specs = required_linkable_specs
        if cumulative_input_filters:
            input_filter_linkables = LinkableSpecSet.merge_iterable(
                predicate.linkable_spec_set for predicate in cumulative_input_filters
            ).dedupe()
            source_linkable_specs = required_linkable_specs.merge(input_filter_linkables).dedupe()

        if source_node_recipe is None:
            logger.debug(
                LazyFormat(
                    "Looking for a simple metric recipe",
                    simple_metric=simple_metric_recipe.simple_metric_input.name,
                    spec_properties=spec_properties,
                    required_linkable_specs=source_linkable_specs,
                )
            )

            # An unbounded cumulative metric needs every fact preceding each requested output date.
            time_constraint = (
                cumulative_metric_adjusted_time_constraint
                if cumulative
                else predicate_pushdown_state.time_range_constraint
            )
            if uses_offset or time_constraint is None:
                simple_metric_input_ppd_state = PredicatePushdownState.without_time_range_constraint(
                    predicate_pushdown_state
                )
            else:
                simple_metric_input_ppd_state = PredicatePushdownState.with_time_range_constraint(
                    predicate_pushdown_state, time_range_constraint=time_constraint
                )

            with ExecutionTimer() as execution_timer:
                source_node_recipe = self._find_source_node_recipe(
                    FindSourceNodeRecipeInput(
                        simple_metric_input_specs=spec_properties.simple_metric_input_specs,
                        predicate_pushdown_state=simple_metric_input_ppd_state,
                        linkable_spec_set=source_linkable_specs,
                        optimizations=option_set.optimizations,
                    )
                )

            logger.debug(
                LazyFormat(
                    "Finished source node recipe search",
                    source_node_count=len(self._source_node_set.source_nodes_for_metric_queries),
                    duration=execution_timer.total_duration,
                )
            )

        logger.debug(LazyFormat("Found source node recipe", source_node_recipe=source_node_recipe))

        if source_node_recipe is None:
            raise UnableToSatisfyQueryError(
                LazyFormat(
                    "Unable to join all items in request.",
                    simple_metric_recipe=simple_metric_recipe,
                    required_linkable_specs=source_linkable_specs,
                ).evaluated_value
            )

        queried_agg_time_dimension_specs = tuple(simple_metric_recipe.queried_agg_time_dimension_specs)

        required_agg_time_dimension_specs = tuple(
            FrozenOrderedSet(required_linkable_specs.time_dimension_specs).intersection(
                self._metric_lookup.get_aggregation_time_dimension_specs(
                    metric_reference=MetricReference(simple_metric_input.name),
                )
            )
        )
        base_required_agg_time_dimension_specs = tuple(
            TimeDimensionSpec.with_base_grains(required_agg_time_dimension_specs)
        )

        unaggregated_simple_metric_input_node: DataflowPlanNode = source_node_recipe.source_node
        join_targets: Sequence[JoinDescription] = source_node_recipe.join_targets
        if cumulative_input_filters:
            balance_specs = required_linkable_specs.replace_custom_granularity_with_base_granularity().dedupe()
            if cumulative_metric_adjusted_time_constraint and not uses_offset:
                # Retain metric_time for the final range constraint. Replace it with a balance date
                # only when expanding a time group, otherwise each transaction must count just once.
                time_spec = self._get_minimum_metric_time_spec_for_metric(simple_metric_input.metric_reference)
                balance_specs = balance_specs.add_specs(time_dimension_specs=(time_spec,)).dedupe()
                if base_required_agg_time_dimension_specs and time_spec not in base_required_agg_time_dimension_specs:
                    base_required_agg_time_dimension_specs += (time_spec,)

            # A dimension with a validity window is matched on the balance date, the same as without an input filter.
            # To do that, keep the join keys here and repeat the joins after transactions are expanded to balance dates.
            join_after_expansion = bool(base_required_agg_time_dimension_specs) and any(
                join_target.validity_window is not None for join_target in join_targets
            )
            if join_after_expansion:
                balance_specs = self._replace_joined_specs_with_join_keys(
                    source_node=unaggregated_simple_metric_input_node,
                    join_targets=join_targets,
                    linkable_specs=balance_specs,
                )

            # Evaluate input filters on the transaction date and keep mixed predicates intact.
            unaggregated_simple_metric_input_node = self._build_pre_aggregation_plan(
                source_node=unaggregated_simple_metric_input_node,
                join_targets=join_targets,
                custom_granularity_specs=input_filter_linkables.time_dimension_specs_with_custom_grain,
                where_filter_specs=cumulative_input_filters,
                specs_to_keep_for_aggregation=balance_specs.as_instance_spec_set.merge(
                    InstanceSpecSet(simple_metric_input_specs=(simple_metric_input_spec,))
                ),
            )
            if not join_after_expansion:
                join_targets = ()

        # If a cumulative metric is queried with metric_time / agg_time_dimension, join over time range.
        # Otherwise, the simple-metric input will be aggregated over all time.
        if cumulative and base_required_agg_time_dimension_specs:
            unaggregated_simple_metric_input_node = JoinOverTimeRangeNode.create(
                parent_node=unaggregated_simple_metric_input_node,
                queried_agg_time_dimension_specs=base_required_agg_time_dimension_specs,
                window=cumulative_window,
                grain_to_date=cumulative_grain_to_date,
                # Note: we use the original constraint here because the JoinOverTimeRangeNode will eventually get
                # rendered with an interval that expands the join window
                time_range_constraint=(predicate_pushdown_state.time_range_constraint if not uses_offset else None),
            )

        # If querying an offset metric, join to time spine before aggregation.
        remaining_specs = required_linkable_specs
        use_offset_custom_granularity_node = bool(
            before_aggregation_time_spine_join_description
            and before_aggregation_time_spine_join_description.custom_offset_window
            and {spec.time_granularity_name for spec in queried_agg_time_dimension_specs}
            == {before_aggregation_time_spine_join_description.custom_offset_window.granularity}
        )
        # Bound the output spine itself for a standard shift. A named date (e.g. booking__ds)
        # can shift while metric_time on the fact still refers to the original month.
        bound_shifted_spine = bool(
            before_aggregation_time_spine_join_description
            and before_aggregation_time_spine_join_description.standard_offset_window
        )
        if before_aggregation_time_spine_join_description and queried_agg_time_dimension_specs:
            spine_specs = queried_agg_time_dimension_specs
            if (
                before_aggregation_time_spine_join_description.custom_offset_window
                and not use_offset_custom_granularity_node
            ):
                # Time-only filters are consumed on the spine. A mixed predicate still needs the shifted
                # aggregation date along with the original fact dimensions after the join.
                remaining_specs = queried_linkable_specs.merge(
                    LinkableSpecSet.merge_iterable(
                        predicate.linkable_spec_set for predicate in simple_metric_recipe.pre_aggregation_filter_specs
                    )
                ).dedupe()
                spine_specs = tuple(
                    spec for spec in remaining_specs.time_dimension_specs if spec in required_agg_time_dimension_specs
                )
            unaggregated_simple_metric_input_node = self._build_time_spine_join_node_for_before_aggregation(
                join_description=before_aggregation_time_spine_join_description,
                alignment=self._query_helper.offset_input_alignment(
                    queried_agg_time_dimension_specs,
                    required_agg_time_dimension_specs,
                    first_join=before_aggregation_time_spine_join_description,
                ),
                time_range_constraint=predicate_pushdown_state.time_range_constraint if bound_shifted_spine else None,
                spec_properties=spec_properties,
                queried_agg_time_dimension_specs=spine_specs,
                metric_source_node=unaggregated_simple_metric_input_node,
                use_offset_custom_granularity_node=use_offset_custom_granularity_node,
            )

        custom_granularity_specs_to_join = [
            spec
            for spec in remaining_specs.time_dimension_specs_with_custom_grain
            # In some circumstances, the custom grain has already been joined.
            if (not use_offset_custom_granularity_node)
            and (spec not in source_node_recipe.all_linkable_specs_required_for_source_nodes.as_tuple)
        ]
        # Only unshifted, grouped balances are bounded on the cumulative time spine. With a named
        # date such as booking__ds, filtering metric_time again would discard earlier facts in the window.
        time_range_constraint_to_apply = None
        if before_aggregation_time_spine_join_description or (
            cumulative_metric_adjusted_time_constraint and (uses_offset or not queried_agg_time_dimension_specs)
        ):
            time_range_constraint_to_apply = predicate_pushdown_state.time_range_constraint
        specs_to_keep_for_aggregation = InstanceSpecSet(simple_metric_input_specs=(simple_metric_input_spec,)).merge(
            InstanceSpecSet.create_from_specs(queried_linkable_specs.as_tuple)
        )
        unaggregated_simple_metric_input_node = self._build_pre_aggregation_plan(
            source_node=unaggregated_simple_metric_input_node,
            join_targets=join_targets,
            custom_granularity_specs=custom_granularity_specs_to_join,
            where_filter_specs=pre_aggregation_filter_specs,
            time_range_constraint=None if bound_shifted_spine else time_range_constraint_to_apply,
            specs_to_keep_for_aggregation=specs_to_keep_for_aggregation,
            spec_properties=spec_properties,
            queried_linkable_specs_for_semi_additive_join=queried_linkable_specs,
            closing_time_spec=closing_time_spec,
            filter_specs_after_closing=filter_specs_after_closing,
        )

        aggregate_node = AggregateSimpleMetricInputsNode.create(
            parent_node=unaggregated_simple_metric_input_node,
            null_fill_value_mapping=NullFillValueMapping.create_from_simple_metric_recipe(simple_metric_recipe),
        )

        filter_inputs = {
            spec for filter_spec in simple_metric_recipe.deferred_filter_specs for spec in filter_spec.linkable_specs
        }
        hidden_filter_inputs = filter_inputs.difference(queried_linkable_specs)
        if not hidden_filter_inputs.issubset(required_agg_time_dimension_specs):
            # An ungrouped fact dimension has no value on a filled date. Substituting NULL would
            # incorrectly suppress empty dates for a fact-only condition in a conjunction.
            raise UnableToSatisfyQueryError(
                "A filter mixing aggregation time and an ungrouped dimension cannot be applied to filled dates. "
                "Group by the dimension or, for AND conditions, use separate filters for time and the dimension."
            )

        output_node: DataflowPlanNode = aggregate_node
        if after_aggregation_time_spine_join_description and queried_agg_time_dimension_specs:
            output_node = self._build_time_spine_join_node_for_after_aggregation(
                join_description=after_aggregation_time_spine_join_description,
                source_node=aggregate_node,
                filter_time_specs=tuple(spec for spec in required_agg_time_dimension_specs if spec in filter_inputs),
                split_weeks=not uses_offset and simple_metric_input.agg_time_dimension_grain < TimeGranularity.WEEK,
                queried_agg_time_dimension_specs=queried_agg_time_dimension_specs,
                time_range_constraint=predicate_pushdown_state.time_range_constraint,
            )

        if simple_metric_recipe.deferred_filter_specs:
            output_node = WhereFilterNode.create(
                parent_node=output_node,
                filter_specs=simple_metric_recipe.deferred_filter_specs,
                always_apply=True,
            )

        if hidden_filter_inputs:
            # A requested day determines its month or date parts. Finer filters (e.g. day on
            # month) can match the same aggregate more than once, so collapse those repeats.
            finest_grain = min(
                TimeGranularity.DAY.to_int(),
                min(spec.base_granularity_sort_key for spec in required_agg_time_dimension_specs),
            )
            output_node = SelectorNode.create(
                parent_node=output_node,
                include_specs=self._node_data_set_resolver.get_output_data_set(aggregate_node).instance_set.spec_set,
                distinct=not any(
                    not spec.has_custom_grain and spec.base_granularity_sort_key == finest_grain
                    for spec in queried_agg_time_dimension_specs
                ),
            )

        return output_node

    def _replace_joined_specs_with_join_keys(
        self, source_node: DataflowPlanNode, join_targets: Sequence[JoinDescription], linkable_specs: LinkableSpecSet
    ) -> LinkableSpecSet:
        """Return the specs that `source_node` must output so that `join_targets` can supply the rest later."""
        source_specs = self._node_data_set_resolver.get_output_data_set(
            source_node
        ).instance_set.spec_set.linkable_specs
        join_key_specs: List[LinkableInstanceSpec] = []
        for join_target in join_targets:
            if join_target.join_on_entity is not None:
                join_key_specs.append(EntitySpec.create_from_reference(join_target.join_on_entity))
            join_key_specs.extend(
                partition.start_node_dimension_spec for partition in join_target.join_on_partition_dimensions
            )
            join_key_specs.extend(
                partition.start_node_time_dimension_spec for partition in join_target.join_on_partition_time_dimensions
            )
        return LinkableSpecSet.create_from_specs(
            tuple(spec for spec in linkable_specs.as_tuple if spec in source_specs) + tuple(join_key_specs)
        ).dedupe()

    def _build_pre_aggregation_plan(
        self,
        source_node: DataflowPlanNode,
        specs_to_keep_for_aggregation: InstanceSpecSet,
        join_targets: Sequence[JoinDescription] = (),
        custom_granularity_specs: Sequence[TimeDimensionSpec] = (),
        where_filter_specs: Sequence[WhereFilterSpec] = (),
        time_range_constraint: Optional[TimeRangeConstraint] = None,
        spec_properties: Optional[SimpleMetricInputSpecProperties] = None,
        queried_linkable_specs_for_semi_additive_join: Optional[LinkableSpecSet] = None,
        closing_time_spec: Optional[TimeDimensionSpec] = None,
        filter_specs_after_closing: Sequence[WhereFilterSpec] = (),
        distinct: bool = False,
    ) -> DataflowPlanNode:
        """Adds standard pre-aggegation steps after building source node and before aggregation.

        If `closing_time_spec` is set, only the rows at its latest value remain after `where_filter_specs` are applied.
        `filter_specs_after_closing` run on those rows, so they can't change which time is the latest.
        """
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
            where_filter_specs=(*where_filter_specs, *filter_specs_after_closing),
            time_range_constraint=time_range_constraint,
            spec_properties=spec_properties,
            non_additive_dimension_spec=non_additive_dimension_spec,
        )
        if closing_time_spec is not None:
            specs_to_keep_before_constraints = specs_to_keep_before_constraints.merge(
                InstanceSpecSet.create_from_specs((closing_time_spec,))
            ).dedupe()
        output_node = SelectorNode.create(parent_node=output_node, include_specs=specs_to_keep_before_constraints)

        if len(where_filter_specs) > 0:
            output_node = WhereFilterNode.create(parent_node=output_node, filter_specs=where_filter_specs)

        if time_range_constraint:
            output_node = ConstrainTimeRangeNode.create(
                parent_node=output_node, time_range_constraint=time_range_constraint
            )

        if closing_time_spec is not None:
            output_node = SemiAdditiveJoinNode.create(
                parent_node=output_node,
                entity_references=(),
                time_dimension_spec=closing_time_spec,
                agg_by_function=AggregationType.MAX,
            )
            if len(filter_specs_after_closing) > 0:
                output_node = WhereFilterNode.create(parent_node=output_node, filter_specs=filter_specs_after_closing)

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

    def _choose_time_spine_metric_time_nodes(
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
        constrain_physical_time: bool = False,
        split_weeks: bool = False,
    ) -> DataflowPlanNode:
        """Return the time spine node needed to satisfy the specs."""
        required_specs = tuple(queried_time_spine_specs)
        if join_on_time_dimension_spec not in required_specs:
            required_specs = (join_on_time_dimension_spec,) + required_specs

        specs_to_keep_for_aggregation = required_specs  # Filter to specs should not include where filter specs

        for filter_spec in where_filter_specs:
            for time_dimension_spec in filter_spec.linkable_spec_set.time_dimension_specs:
                if time_dimension_spec not in required_specs:
                    required_specs += (time_dimension_spec,)

        should_dedupe = False
        custom_grain_specs_to_join: Tuple[TimeDimensionSpec, ...] = ()
        # A zero-period offset uses the original spine dates without an ordinal lookup or LEAD windows.
        if custom_offset_window and custom_offset_window.count:
            constraint_grain = self._get_base_grain_for_custom_grain(custom_offset_window.granularity)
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
            if not use_offset_custom_granularity_node:
                # Look up filter-only calendar labels on the shifted base date.
                required_specs, custom_grain_specs_to_join = time_spine_projection(required_specs, ())
            time_spine_node = self.build_custom_offset_time_spine_node(
                offset_window=custom_offset_window,
                required_time_spine_specs=required_specs,
                use_offset_custom_granularity_node=use_offset_custom_granularity_node,
            )
            specs_to_keep_for_aggregation = self._node_data_set_resolver.get_output_data_set(
                time_spine_node
            ).instance_set.spec_set.time_dimension_specs
        else:
            # A weekly spine loses January days in the week of December 30. Finer facts
            # need both portions of the week, but weekly facts belong to the start date.
            source_specs = required_specs
            if split_weeks:
                grains = {spec.base_granularity or TimeGranularity.DAY for spec in required_specs}
                if min(grains) is TimeGranularity.WEEK and len(grains) > 1:
                    day = ExpandedTimeGranularity.from_time_granularity(TimeGranularity.DAY)
                    source_specs += (DataSet.metric_time_dimension_spec(day),)
            time_spine_sources = self._choose_time_spine_sources(source_specs)
            smallest_time_spine_source = time_spine_sources[0]  # these are already sorted by base grain
            read_node = self._choose_time_spine_read_node(smallest_time_spine_source)
            constraint_grain = smallest_time_spine_source.base_granularity
            if time_range_constraint and (
                constrain_physical_time or not DataSet.is_time_constraint_spec(join_on_time_dimension_spec)
            ):
                # A named date, extracted part or custom label needs a physical key until the range is applied.
                required_specs += (
                    DataSet.metric_time_dimension_spec(ExpandedTimeGranularity.from_time_granularity(constraint_grain)),
                )
                # A partial day still needs midnight from a daily spine. Expand only the spine range,
                # leaving the fact predicate at its original precision.
                time_range_constraint = self._time_period_adjuster.expand_time_constraint_to_fill_granularity(
                    time_constraint=time_range_constraint, granularity=max(constraint_grain, TimeGranularity.SECOND)
                )

            required_specs, custom_grain_specs_to_join = time_spine_projection(
                required_specs, smallest_time_spine_source.custom_grain_names
            )
            time_spine_node = alias_time_spine(read_node, required_specs)
            # If the base grain of the time spine isn't selected, it will have duplicate rows that need deduping.
            should_dedupe = ExpandedTimeGranularity.from_time_granularity(
                smallest_time_spine_source.base_granularity
            ) not in {spec.time_granularity for spec in specs_to_keep_for_aggregation}

        return self._build_pre_aggregation_plan(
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
            return OffsetCustomGranularityNode.create(
                time_spine_node=time_spine_read_node,
                offset_window=offset_window,
                required_time_spine_specs=required_time_spine_specs,
            )

        return OffsetBaseGrainByCustomGrainNode.create(
            time_spine_node=time_spine_read_node,
            offset_window=offset_window,
            required_time_spine_specs=required_time_spine_specs,
        )

    def _sort_by_base_granularity(self, time_dimension_specs: Iterable[TimeDimensionSpec]) -> List[TimeDimensionSpec]:
        """Sort the time dimensions by their base granularity.

        Specs with date part will come after specs without it. Standard grains will come before custom.
        """
        return sorted(
            time_dimension_specs,
            key=lambda spec: (
                spec.date_part is not None,
                spec.has_custom_grain,
                spec.base_granularity_sort_key,
            ),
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

    class _EvaluationNodeToDataflowNodeConverter(MetricQueryNodeVisitor[DataflowPlanNode]):
        """Visitor that returns the appropriate dataflow branch for each metric evaluation node."""

        def __init__(
            self,
            dataflow_plan_builder: DataflowPlanBuilder,
            filter_spec_factory: WhereFilterSpecFactory,
            input_dataflow_plan_nodes: Iterable[DataflowPlanNode],
            option_set: DataflowPlanOptionSet,
            simple_metric_node_cache: ResultCache[BuildAnyMetricOutputNodeInput, DataflowPlanNode],
        ) -> None:
            self._dataflow_plan_builder = dataflow_plan_builder
            self._filter_spec_factory = filter_spec_factory
            self._option_set = option_set
            self._input_dataflow_plan_nodes = tuple(input_dataflow_plan_nodes)
            self._simple_metric_node_cache = simple_metric_node_cache

        @override
        def visit_simple_metrics_query_node(self, node: SimpleMetricsQueryNode) -> DataflowPlanNode:
            simple_metric_nodes: list[DataflowPlanNode] = []

            for simple_metric_spec in node.output_metric_specs:
                build_node_input = BuildAnyMetricOutputNodeInput(
                    metric_query_descriptor=MetricQueryDescriptor.create(
                        computed_metric_specs=(simple_metric_spec,),
                        passthrough_metric_specs=(),
                        group_by_item_specs=node.query_properties.group_by_item_specs,
                        predicate_pushdown_state=node.query_properties.predicate_pushdown_state,
                    ),
                    optimizations=self._option_set.optimizations,
                )

                cache_entry = self._simple_metric_node_cache.get(build_node_input)
                if cache_entry is not None:
                    simple_metric_node = cache_entry.value
                else:
                    simple_metric_node = self._simple_metric_node_cache.set_and_get(
                        key=build_node_input,
                        value=self._dataflow_plan_builder._build_simple_metric_output_node(
                            metric_spec=simple_metric_spec,
                            queried_linkable_specs=node.query_properties.group_by_item_spec_set,
                            filter_spec_factory=self._filter_spec_factory,
                            predicate_pushdown_state=node.query_properties.predicate_pushdown_state,
                            option_set=self._option_set,
                        ),
                    )
                simple_metric_nodes.append(simple_metric_node)

            if len(simple_metric_nodes) == 1:
                return simple_metric_nodes[0]

            return CombineAggregatedOutputsNode.create(simple_metric_nodes)

        @override
        def visit_cumulative_metric_query_node(self, node: CumulativeMetricQueryNode) -> DataflowPlanNode:
            return self._dataflow_plan_builder._build_cumulative_metric_output_node(
                metric_spec=node.metric_spec,
                queried_linkable_specs=node.query_properties.group_by_item_spec_set,
                filter_spec_factory=self._filter_spec_factory,
                predicate_pushdown_state=node.query_properties.predicate_pushdown_state,
                option_set=self._option_set,
            )

        @override
        def visit_conversion_metric_query_node(self, node: ConversionMetricQueryNode) -> DataflowPlanNode:
            return self._dataflow_plan_builder._build_conversion_metric_output_node(
                metric_spec=node.metric_spec,
                queried_linkable_specs=node.query_properties.group_by_item_spec_set,
                filter_spec_factory=self._filter_spec_factory,
                predicate_pushdown_state=node.query_properties.predicate_pushdown_state,
                option_set=self._option_set,
            )

        @override
        def visit_derived_metrics_query_node(self, node: DerivedMetricsQueryNode) -> DataflowPlanNode:
            derived_metric_nodes = []
            for computed_metric_spec in node.computed_metric_specs:
                result_for_one_computed_spec = self._dataflow_plan_builder._build_derived_metric_output_node(
                    metric_spec=computed_metric_spec,
                    passthrough_metric_specs=node.passthrough_metric_specs,
                    queried_linkable_specs=node.query_properties.group_by_item_spec_set,
                    predicate_pushdown_state=node.query_properties.predicate_pushdown_state,
                    option_set=self._option_set,
                    input_dataflow_plan_nodes=self._input_dataflow_plan_nodes,
                )
                derived_metric_nodes.append(result_for_one_computed_spec)

            derived_metric_node_count = len(derived_metric_nodes)
            if derived_metric_node_count == 0:
                raise MetricFlowInternalError(
                    LazyFormat(
                        "No derived metric nodes generated",
                        node=node,
                    )
                )
            elif derived_metric_node_count == 1:
                return derived_metric_nodes[0]
            else:
                return CombineAggregatedOutputsNode.create(derived_metric_nodes)

        @override
        def visit_top_level_query_node(self, node: TopLevelQueryNode) -> DataflowPlanNode:
            input_dataflow_plan_node_count = len(self._input_dataflow_plan_nodes)
            if input_dataflow_plan_node_count == 0:
                raise MetricFlowInternalError(
                    LazyFormat(
                        "A top level query node requires input dataflow plan nodes",
                        node=node,
                    )
                )
            elif input_dataflow_plan_node_count == 1:
                return self._input_dataflow_plan_nodes[0]
            else:
                return CombineAggregatedOutputsNode.create(
                    self._input_dataflow_plan_nodes,
                )
