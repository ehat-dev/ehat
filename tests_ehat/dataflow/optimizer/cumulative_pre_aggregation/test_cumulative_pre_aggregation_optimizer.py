from __future__ import annotations

import copy
import logging
from typing import List, Mapping, Tuple

import pytest
from ehat_semantics.dag.ehat_dag import DagId
from ehat_semantics.dag.id_prefix import StaticIdPrefix
from ehat_semantics.filters.time_constraint import TimeRangeConstraint
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from ehat_semantics.query.query_parser import EhatQueryParser
from ehat_semantics.specs.dunder_column_association_resolver import DunderColumnAssociationResolver
from ehat_semantics.specs.metadata_spec import MetadataSpec
from ehat_semantics.specs.query_spec import EhatQuerySpec
from ehat_semantics.specs.spec_set import InstanceSpecSet
from ehat_semantics.specs.time_dimension_spec import TimeDimensionSpec
from ehat_semantics.sql.sql_join_type import SqlJoinType
from ehat_semantics.toolkit.ehat_logging.lazy_formattable import LazyFormat
from typing_extensions import override

from ehat.dataflow.builder.dataflow_plan_builder import DataflowPlanBuilder
from ehat.dataflow.builder.source_node import SourceNodeBuilder
from ehat.dataflow.dataflow_plan import DataflowPlan, DataflowPlanNode
from ehat.dataflow.dataflow_plan_visitor import DataflowPlanNodeVisitorWithDefaultHandler
from ehat.dataflow.nodes.aggregate_simple_metric_inputs import AggregateSimpleMetricInputsNode
from ehat.dataflow.nodes.combine_aggregated_outputs import CombineAggregatedOutputsNode
from ehat.dataflow.nodes.constrain_time import ConstrainTimeRangeNode
from ehat.dataflow.nodes.filter_elements import SelectorNode
from ehat.dataflow.nodes.join_over_time import JoinOverTimeRangeNode
from ehat.dataflow.nodes.join_to_base import (
    JoinDescription,
    JoinOnEntitiesNode,
    PartitionTimeDimensionJoinDescription,
)
from ehat.dataflow.nodes.join_to_time_spine import JoinToTimeSpineNode
from ehat.dataflow.nodes.semi_additive_join import SemiAdditiveJoinNode
from ehat.dataflow.nodes.where_filter import WhereFilterNode
from ehat.dataflow.nodes.window_reaggregation_node import WindowReaggregationNode
from ehat.dataflow.optimizer.cumulative_pre_aggregation.cumulative_pre_aggregation_optimizer import (
    CumulativePreAggregationOptimizer,
)
from ehat.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from ehat.dataset.convert_semantic_model import SemanticModelToDataSetConverter
from ehat.plan_conversion.to_sql_plan.dataflow_to_sql import DataflowToSqlPlanConverter
from ehat.plan_conversion.to_sql_plan.dataflow_to_subquery import DataflowNodeToSqlSubqueryVisitor
from ehat.protocols.sql_client import SqlEngine
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from ehat_semantic_interfaces.implementations.filters.where_filter import PydanticWhereFilter
from ehat_semantic_interfaces.implementations.metric import (
    PydanticCumulativeTypeParams,
    PydanticMetric,
    PydanticMetricInput,
    PydanticMetricTimeWindow,
    PydanticMetricTypeParams,
)
from ehat_semantic_interfaces.naming.keywords import METRIC_TIME_ELEMENT_NAME
from ehat_semantic_interfaces.test_utils import as_datetime
from ehat_semantic_interfaces.type_enums import AggregationType, MetricType
from ehat_semantic_interfaces.type_enums.time_granularity import TimeGranularity
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture, SemanticManifestSetup

logger = logging.getLogger(__name__)


class SubgraphNodeCollector(DataflowPlanNodeVisitorWithDefaultHandler[None]):
    """Collects typed nodes in a `DataflowPlan` subgraph without using `isinstance()`."""

    def __init__(self) -> None:
        """Initializer."""
        self.join_over_time_nodes: List[JoinOverTimeRangeNode] = []
        self.aggregate_nodes: List[AggregateSimpleMetricInputsNode] = []
        self.selector_nodes: List[SelectorNode] = []
        self.where_nodes: List[WhereFilterNode] = []
        self.join_on_entities_nodes: List[JoinOnEntitiesNode] = []
        self.window_reaggregation_nodes: List[WindowReaggregationNode] = []
        self._visited: set[DataflowPlanNode] = set()

    @override
    def _default_handler(self, node: DataflowPlanNode) -> None:
        if node in self._visited:
            return
        self._visited.add(node)
        for parent in node.parent_nodes:
            parent.accept(self)

    @override
    def visit_join_over_time_range_node(self, node: JoinOverTimeRangeNode) -> None:
        if node in self._visited:
            return
        self._visited.add(node)
        self.join_over_time_nodes.append(node)
        for parent in node.parent_nodes:
            parent.accept(self)

    @override
    def visit_aggregate_simple_metric_inputs_node(self, node: AggregateSimpleMetricInputsNode) -> None:
        if node in self._visited:
            return
        self._visited.add(node)
        self.aggregate_nodes.append(node)
        for parent in node.parent_nodes:
            parent.accept(self)

    @override
    def visit_selector_node(self, node: SelectorNode) -> None:
        if node in self._visited:
            return
        self._visited.add(node)
        self.selector_nodes.append(node)
        for parent in node.parent_nodes:
            parent.accept(self)

    @override
    def visit_where_constraint_node(self, node: WhereFilterNode) -> None:
        if node in self._visited:
            return
        self._visited.add(node)
        self.where_nodes.append(node)
        for parent in node.parent_nodes:
            parent.accept(self)

    @override
    def visit_join_on_entities_node(self, node: JoinOnEntitiesNode) -> None:
        if node in self._visited:
            return
        self._visited.add(node)
        self.join_on_entities_nodes.append(node)
        for parent in node.parent_nodes:
            parent.accept(self)

    @override
    def visit_window_reaggregation_node(self, node: WindowReaggregationNode) -> None:
        if node in self._visited:
            return
        self._visited.add(node)
        self.window_reaggregation_nodes.append(node)
        for parent in node.parent_nodes:
            parent.accept(self)


def collect_subgraph(node: DataflowPlanNode) -> SubgraphNodeCollector:
    """Walk `node` and return all collected typed nodes in its upstream subgraph."""
    collector = SubgraphNodeCollector()
    node.accept(collector)
    return collector


def _assert_not_pre_aggregated(base_node: DataflowPlanNode, optimized_node: DataflowPlanNode) -> None:
    """Fail if anything moved below the range join. Adding the distinct source times to that join is allowed."""
    base_nodes, optimized_nodes = collect_subgraph(base_node), collect_subgraph(optimized_node)
    base_sources = [node.parent_node for node in base_nodes.join_over_time_nodes]
    optimized_sources = [node.parent_node for node in optimized_nodes.join_over_time_nodes]
    if optimized_sources != base_sources or any(node.last_time_only for node in optimized_nodes.join_over_time_nodes):
        pytest.fail(f"Expected the range join to read the same rows: {base_sources} -> {optimized_sources}")
    if len(optimized_nodes.where_nodes) != len(base_nodes.where_nodes):
        pytest.fail(f"Expected the same filters: {base_nodes.where_nodes} -> {optimized_nodes.where_nodes}")


def _make_optimizer(fixture: EhatEngineTestFixture) -> CumulativePreAggregationOptimizer:
    node_output_resolver = DataflowNodeToSqlSubqueryVisitor(
        column_association_resolver=fixture.column_association_resolver,
        semantic_manifest_lookup=fixture.semantic_manifest_lookup,
    )
    return CumulativePreAggregationOptimizer(
        semantic_manifest_lookup=fixture.semantic_manifest_lookup,
        node_data_set_resolver=node_output_resolver,
        column_association_resolver=fixture.column_association_resolver,
    )


def _run_optimizer_directly(
    fixture: EhatEngineTestFixture,
    query_spec: EhatQuerySpec,
) -> Tuple[DataflowPlan, DataflowPlan]:
    """Builds a SOURCE_SCAN-optimized plan and runs `CumulativePreAggregationOptimizer.optimize` directly."""
    plan_builder: DataflowPlanBuilder = fixture.dataflow_plan_builder
    base_plan = plan_builder.build_plan(
        query_spec=query_spec,
        optimizations=frozenset((DataflowPlanOptimization.SOURCE_SCAN,)),
    )
    optimized_plan = _make_optimizer(fixture).optimize(base_plan)
    return base_plan, optimized_plan


def _assert_sql_converts_cleanly(
    caplog: pytest.LogCaptureFixture,
    converter: DataflowToSqlPlanConverter,
    node: DataflowPlanNode,
) -> None:
    """Convert `node` to SQL at both O4 and O5 and assert no optimization fallback warnings/errors occur."""
    with caplog.at_level(logging.WARNING):
        for level in (SqlOptimizationLevel.O4, SqlOptimizationLevel.O5):
            result = converter.convert_to_sql_plan(
                sql_engine_type=SqlEngine.DUCKDB,
                dataflow_plan_node=node,
                optimization_level=level,
            )
            assert result.sql_plan is not None
    conversion_failures = [
        rec.getMessage()
        for rec in caplog.records
        if rec.levelno >= logging.ERROR or "falling back" in rec.getMessage().lower()
    ]
    assert not conversion_failures, f"Unexpected SQL conversion errors/fallbacks: {conversion_failures}"


def _build_custom_manifest_components(
    base_fixture: EhatEngineTestFixture,
    extra_metrics: Tuple[PydanticMetric, ...],
) -> Tuple[
    SemanticManifestLookup,
    EhatQueryParser,
    DataflowPlanBuilder,
    DataflowNodeToSqlSubqueryVisitor,
    DataflowToSqlPlanConverter,
    DunderColumnAssociationResolver,
]:
    """Create an in-memory manifest clone with extra metrics and return full planning/SQL components."""
    manifest_copy = copy.deepcopy(base_fixture.semantic_manifest)
    manifest_copy.metrics.extend(extra_metrics)
    lookup = SemanticManifestLookup(manifest_copy)
    resolver = DunderColumnAssociationResolver()
    ds_converter = SemanticModelToDataSetConverter(
        column_association_resolver=resolver,
        manifest_lookup=lookup,
    )
    data_sets = [
        ds_converter.create_sql_source_data_set(sm.reference)
        for sm in sorted(manifest_copy.semantic_models, key=lambda x: x.name)
    ]
    source_node_builder = SourceNodeBuilder(
        column_association_resolver=resolver,
        semantic_manifest_lookup=lookup,
    )
    source_node_set = source_node_builder.create_from_data_sets(data_sets)
    node_output_resolver = DataflowNodeToSqlSubqueryVisitor(
        column_association_resolver=resolver,
        semantic_manifest_lookup=lookup,
    )
    plan_builder = DataflowPlanBuilder(
        source_node_set=source_node_set,
        semantic_manifest_lookup=lookup,
        node_output_resolver=node_output_resolver,
        column_association_resolver=resolver,
        source_node_builder=source_node_builder,
    )
    converter = DataflowToSqlPlanConverter(
        column_association_resolver=resolver,
        semantic_manifest_lookup=lookup,
    )
    parser = EhatQueryParser(semantic_manifest_lookup=lookup)
    return lookup, parser, plan_builder, node_output_resolver, converter, resolver


def test_windowed_cumulative_sum_inserts_pre_aggregation(
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """Windowed cumulative SUM gets a pre-agg AggregateSimpleMetricInputsNode below JoinOverTimeRangeNode."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("trailing_2_months_revenue",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
    ).query_spec

    base_plan, opt_plan = _run_optimizer_directly(fixture, query_spec)

    base_nodes = collect_subgraph(base_plan.sink_node)
    opt_nodes = collect_subgraph(opt_plan.sink_node)
    assert len(base_nodes.join_over_time_nodes) == 1
    assert len(opt_nodes.join_over_time_nodes) == 1
    assert len(collect_subgraph(base_nodes.join_over_time_nodes[0].parent_node).aggregate_nodes) == 0
    assert len(collect_subgraph(opt_nodes.join_over_time_nodes[0].parent_node).aggregate_nodes) == 1


def test_all_time_and_grain_to_date_cumulative_insert_pre_aggregation(
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """All-time (with metric_time) and grain-to-date cumulative SUM both pre-aggregate before range join."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    for metric_name in ("revenue_all_time", "revenue_mtd", "bookings_all_time"):
        query_spec = fixture.query_parser.parse_and_validate_query(
            metric_names=(metric_name,),
            group_by_names=(METRIC_TIME_ELEMENT_NAME,),
        ).query_spec
        _, opt_plan = _run_optimizer_directly(fixture, query_spec)
        opt_nodes = collect_subgraph(opt_plan.sink_node)
        assert len(opt_nodes.join_over_time_nodes) == 1, LazyFormat("Expected JOTR", metric_name=metric_name)
        assert len(collect_subgraph(opt_nodes.join_over_time_nodes[0].parent_node).aggregate_nodes) == 1


def test_filtered_cumulative_pushes_dim_join_and_where_before_range_join(
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """Non-SCD dim join + categorical WHERE filter are pushed below JoinOverTimeRangeNode and pre-aggregated."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("trailing_2_months_revenue",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
        where_constraints=(
            PydanticWhereFilter(where_sql_template="{{ Dimension('user__home_state_latest') }} = 'CA'"),
        ),
    ).query_spec

    base_plan, opt_plan = _run_optimizer_directly(fixture, query_spec)
    base_jotr = collect_subgraph(base_plan.sink_node).join_over_time_nodes[0]
    opt_jotr = collect_subgraph(opt_plan.sink_node).join_over_time_nodes[0]

    assert len(collect_subgraph(base_jotr.parent_node).join_on_entities_nodes) == 0
    assert len(collect_subgraph(base_jotr.parent_node).where_nodes) == 0

    below_opt_jotr = collect_subgraph(opt_jotr.parent_node)
    assert len(below_opt_jotr.join_on_entities_nodes) == 1
    assert len(below_opt_jotr.where_nodes) == 1
    assert len(below_opt_jotr.aggregate_nodes) == 1


def test_mixed_dim_and_metric_time_filters_split_across_range_join(
    caplog: pytest.LogCaptureFixture,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """Dim filter pushes below JoinOverTimeRangeNode while metric_time filter stays above, converting cleanly at O4/O5."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("trailing_2_months_revenue",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
        where_constraints=(
            PydanticWhereFilter(where_sql_template="{{ Dimension('user__home_state_latest') }} = 'CA'"),
            PydanticWhereFilter(where_sql_template="{{ TimeDimension('metric_time', 'day') }} >= '2020-03-01'"),
        ),
        time_constraint_start=as_datetime("2020-02-01"),
        time_constraint_end=as_datetime("2020-06-01"),
    ).query_spec

    _, opt_plan = _run_optimizer_directly(fixture, query_spec)
    opt_nodes = collect_subgraph(opt_plan.sink_node)
    assert len(opt_nodes.join_over_time_nodes) == 1
    below_jotr = collect_subgraph(opt_nodes.join_over_time_nodes[0].parent_node)
    assert len(below_jotr.where_nodes) == 1
    assert len(below_jotr.aggregate_nodes) == 1
    assert len(opt_nodes.where_nodes) == 2

    _assert_sql_converts_cleanly(caplog, fixture.dataflow_to_sql_converter, opt_plan.sink_node)


def test_non_default_grain_with_window_reaggregation_preserves_window_node(
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """Querying trailing_2_months_revenue at year grain pre-aggregates at day grain and keeps WindowReaggregationNode."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("trailing_2_months_revenue",),
        group_by_names=("metric_time__year",),
    ).query_spec

    _, opt_plan = _run_optimizer_directly(fixture, query_spec)
    opt_nodes = collect_subgraph(opt_plan.sink_node)
    assert len(opt_nodes.join_over_time_nodes) == 1
    assert len(opt_nodes.window_reaggregation_nodes) == 1
    assert len(collect_subgraph(opt_nodes.join_over_time_nodes[0].parent_node).aggregate_nodes) == 1


def test_count_distinct_cumulative_is_skipped(
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """COUNT_DISTINCT cumulative metrics (every_two_days_bookers) are not aggregated before the range join."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("every_two_days_bookers",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
    ).query_spec

    base_plan, opt_plan = _run_optimizer_directly(fixture, query_spec)
    _assert_not_pre_aggregated(base_plan.sink_node, opt_plan.sink_node)


def test_average_cumulative_metric_is_split(
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """An AVERAGE is split into a sum and a number of values before the range join."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    avg_cumulative_metric = PydanticMetric(
        name="trailing_7_days_avg_booking_value",
        description="Cumulative AVERAGE metric",
        type=MetricType.CUMULATIVE,
        type_params=PydanticMetricTypeParams(
            cumulative_type_params=PydanticCumulativeTypeParams(
                window=PydanticMetricTimeWindow(count=7, granularity=TimeGranularity.DAY.value),
                metric=PydanticMetricInput(name="average_booking_value"),
            ),
        ),
    )
    lookup, parser, plan_builder, node_output_resolver, _, resolver = _build_custom_manifest_components(
        base_fixture=fixture,
        extra_metrics=(avg_cumulative_metric,),
    )
    query_spec = parser.parse_and_validate_query(
        metric_names=("trailing_7_days_avg_booking_value",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
    ).query_spec
    base_plan = plan_builder.build_plan(
        query_spec=query_spec,
        optimizations=frozenset((DataflowPlanOptimization.SOURCE_SCAN,)),
    )
    optimizer = CumulativePreAggregationOptimizer(
        semantic_manifest_lookup=lookup,
        node_data_set_resolver=node_output_resolver,
        column_association_resolver=resolver,
    )
    opt_plan = optimizer.optimize(base_plan)
    opt_nodes = collect_subgraph(opt_plan.sink_node)
    nodes_below_range_join = collect_subgraph(opt_nodes.join_over_time_nodes[0].parent_node)
    if [node.split_averages for node in nodes_below_range_join.aggregate_nodes] != [True]:
        pytest.fail(f"Expected one aggregation that splits averages in:\n{opt_plan.sink_node.structure_text()}")


def test_primary_key_grain_skips_redundant_pre_aggregation(
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """Grouping cumulative metric on `users_ds_source` by primary entity `user` skips redundant pre-aggregation."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("subdaily_cumulative_window_metric",),
        group_by_names=("metric_time__hour", "user"),
    ).query_spec

    base_plan, opt_plan = _run_optimizer_directly(fixture, query_spec)
    assert opt_plan.sink_node is base_plan.sink_node


def test_independent_cumulative_branches_each_pre_aggregate(
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """Two cumulative SUM metrics with different windows each get their own pre-agg below their range join."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("trailing_2_months_revenue", "revenue_all_time"),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
    ).query_spec

    _, opt_plan = _run_optimizer_directly(fixture, query_spec)
    opt_nodes = collect_subgraph(opt_plan.sink_node)
    assert len(opt_nodes.join_over_time_nodes) == 2
    for jotr in opt_nodes.join_over_time_nodes:
        assert len(collect_subgraph(jotr.parent_node).aggregate_nodes) == 1


def test_source_scan_merged_cumulative_branches_pre_aggregate_together(
    caplog: pytest.LogCaptureFixture,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """Two same-source, same-window cumulative SUM metrics merged by SourceScanOptimizer share one pre-agg."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    sibling_metric = PydanticMetric(
        name="trailing_7_days_instant_bookings",
        description="Sibling 7d cumulative SUM metric on bookings_source",
        type=MetricType.CUMULATIVE,
        type_params=PydanticMetricTypeParams(
            cumulative_type_params=PydanticCumulativeTypeParams(
                window=PydanticMetricTimeWindow(count=7, granularity=TimeGranularity.DAY.value),
                metric=PydanticMetricInput(name="instant_bookings"),
            ),
        ),
    )
    lookup, parser, plan_builder, node_output_resolver, converter, resolver = _build_custom_manifest_components(
        base_fixture=fixture,
        extra_metrics=(sibling_metric,),
    )
    query_spec = parser.parse_and_validate_query(
        metric_names=("trailing_7_days_bookings", "trailing_7_days_instant_bookings"),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
    ).query_spec
    base_plan = plan_builder.build_plan(
        query_spec=query_spec,
        optimizations=frozenset((DataflowPlanOptimization.SOURCE_SCAN,)),
    )
    optimizer = CumulativePreAggregationOptimizer(
        semantic_manifest_lookup=lookup,
        node_data_set_resolver=node_output_resolver,
        column_association_resolver=resolver,
    )
    opt_plan = optimizer.optimize(base_plan)
    opt_nodes = collect_subgraph(opt_plan.sink_node)
    assert len(opt_nodes.join_over_time_nodes) == 1
    below_jotr = collect_subgraph(opt_nodes.join_over_time_nodes[0].parent_node)
    assert len(below_jotr.aggregate_nodes) == 1
    pre_agg_selector = collect_subgraph(below_jotr.aggregate_nodes[0].parent_node).selector_nodes[0]
    assert len(pre_agg_selector.include_specs.simple_metric_input_specs) == 2

    _assert_sql_converts_cleanly(caplog, converter, opt_plan.sink_node)


def test_raw_sql_measure_filter_and_split_raw_sibling_abort_safely(
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """Raw measure filters and raw dimension sibling filters cannot be safely split or deferred past pre-agg."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]

    # Case 1: raw filter referencing a measure (`bookings > 1`) must not be deferred past pre-agg.
    q_measure = fixture.query_parser.parse_and_validate_query(
        metric_names=("bookings_all_time",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
        where_constraints=(PydanticWhereFilter(where_sql_template="bookings > 1"),),
    ).query_spec
    base_measure, opt_measure = _run_optimizer_directly(fixture, q_measure)
    _assert_not_pre_aggregated(base_measure.sink_node, opt_measure.sink_node)

    # Case 2: two filters where one is Jinja and the sibling is raw dim SQL must abort rather than dropping the col.
    q_split = fixture.query_parser.parse_and_validate_query(
        metric_names=("trailing_2_months_revenue",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
        where_constraints=(
            PydanticWhereFilter(where_sql_template="{{ Dimension('user__home_state_latest') }} IS NOT NULL"),
            PydanticWhereFilter(where_sql_template="user__home_state_latest = 'CA'"),
        ),
    ).query_spec
    base_split, opt_split = _run_optimizer_directly(fixture, q_split)
    _assert_not_pre_aggregated(base_split.sink_node, opt_split.sink_node)


def test_mixed_jinja_and_raw_metric_time_filter_stays_post_range(
    caplog: pytest.LogCaptureFixture,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """A single filter mixing Jinja dim + raw `metric_time__day` is NEVER pushed below JoinOverTimeRangeNode."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("trailing_2_months_revenue",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
        where_constraints=(
            PydanticWhereFilter(
                where_sql_template="{{ Dimension('user__home_state_latest') }} = 'CA' AND metric_time__day >= '2020-03-01'"
            ),
        ),
    ).query_spec

    _, opt_plan = _run_optimizer_directly(fixture, query_spec)
    opt_nodes = collect_subgraph(opt_plan.sink_node)
    assert len(opt_nodes.join_over_time_nodes) == 1
    below_jotr = collect_subgraph(opt_nodes.join_over_time_nodes[0].parent_node)
    # Mixed filter references raw `metric_time__day`, so it must stay ABOVE JoinOverTimeRangeNode.
    assert len(below_jotr.where_nodes) == 0
    assert len(opt_nodes.where_nodes) == 1
    assert len(below_jotr.aggregate_nodes) == 1

    _assert_sql_converts_cleanly(caplog, fixture.dataflow_to_sql_converter, opt_plan.sink_node)


def test_entity_linked_agg_time_dim_with_time_constraint_preserves_constraint_spec(
    caplog: pytest.LogCaptureFixture,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """Grouping by `revenue_instance__ds__day` with a time constraint preserves `metric_time__day` cleanly."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("trailing_2_months_revenue",),
        group_by_names=("revenue_instance__ds__day",),
        time_constraint_start=as_datetime("2020-03-05"),
        time_constraint_end=as_datetime("2020-06-05"),
    ).query_spec

    _, opt_plan = _run_optimizer_directly(fixture, query_spec)
    opt_nodes = collect_subgraph(opt_plan.sink_node)
    assert len(opt_nodes.join_over_time_nodes) == 1
    assert len(collect_subgraph(opt_nodes.join_over_time_nodes[0].parent_node).aggregate_nodes) == 1

    _assert_sql_converts_cleanly(caplog, fixture.dataflow_to_sql_converter, opt_plan.sink_node)


def test_plan_builder_applies_cumulative_pre_aggregation_by_default(
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """`build_plan()` aggregates before the range join unless the caller passes an empty set of optimizations."""
    assert DataflowPlanOptimization.CUMULATIVE_PRE_AGGREGATION in DataflowPlanOptimization.all_optimizations()

    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("trailing_2_months_revenue",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
        time_constraint_start=as_datetime("2020-03-01"),
        time_constraint_end=as_datetime("2020-06-01"),
    ).query_spec

    default_plan = fixture.dataflow_plan_builder.build_plan(query_spec)
    plan_without_optimizations = fixture.dataflow_plan_builder.build_plan(query_spec, optimizations=frozenset())
    for plan, expected_aggregate_node_count in ((default_plan, 1), (plan_without_optimizations, 0)):
        nodes = collect_subgraph(plan.sink_node)
        assert len(nodes.join_over_time_nodes) == 1
        aggregate_nodes = collect_subgraph(nodes.join_over_time_nodes[0].parent_node).aggregate_nodes
        assert len(aggregate_nodes) == expected_aggregate_node_count


def test_selector_distinct_and_metadata_specs_fall_back_untouched(
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """`SelectorNode(distinct=True)` or `metadata_specs` in the outer selector falls back untouched."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("trailing_2_months_revenue",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
    ).query_spec

    base_plan = fixture.dataflow_plan_builder.build_plan(
        query_spec=query_spec,
        optimizations=frozenset((DataflowPlanOptimization.SOURCE_SCAN,)),
    )
    base_nodes = collect_subgraph(base_plan.sink_node)
    agg_node = base_nodes.aggregate_nodes[0]
    outer_selector = collect_subgraph(agg_node.parent_node).selector_nodes[0]
    optimizer = _make_optimizer(fixture)

    # Case 1: distinct=True
    distinct_selector = SelectorNode.create(
        parent_node=outer_selector.parent_node,
        include_specs=outer_selector.include_specs,
        distinct=True,
    )
    distinct_agg = agg_node.with_new_parents((distinct_selector,))
    opt_distinct = optimizer.optimize(
        DataflowPlan(
            plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
            sink_nodes=[distinct_agg],
        )
    )
    _assert_not_pre_aggregated(distinct_agg, opt_distinct.sink_node)

    # Case 2: metadata_specs present
    meta_specs = InstanceSpecSet(
        metric_specs=outer_selector.include_specs.metric_specs,
        simple_metric_input_specs=outer_selector.include_specs.simple_metric_input_specs,
        dimension_specs=outer_selector.include_specs.dimension_specs,
        entity_specs=outer_selector.include_specs.entity_specs,
        time_dimension_specs=outer_selector.include_specs.time_dimension_specs,
        group_by_metric_specs=outer_selector.include_specs.group_by_metric_specs,
        metadata_specs=(MetadataSpec(element_name="meta_col"),),
    )
    meta_selector = SelectorNode.create(parent_node=outer_selector.parent_node, include_specs=meta_specs)
    meta_agg = agg_node.with_new_parents((meta_selector,))
    opt_meta = optimizer.optimize(
        DataflowPlan(
            plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
            sink_nodes=[meta_agg],
        )
    )
    _assert_not_pre_aggregated(meta_agg, opt_meta.sink_node)


def test_where_filter_always_apply_is_preserved(
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """`WhereFilterNode(always_apply=True)` is preserved on both pushed and post-range filter nodes."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("trailing_2_months_revenue",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
        where_constraints=(
            PydanticWhereFilter(where_sql_template="{{ Dimension('user__home_state_latest') }} = 'CA'"),
            PydanticWhereFilter(where_sql_template="{{ TimeDimension('metric_time', 'day') }} >= '2020-03-01'"),
        ),
    ).query_spec

    base_plan = fixture.dataflow_plan_builder.build_plan(
        query_spec=query_spec,
        optimizations=frozenset((DataflowPlanOptimization.SOURCE_SCAN,)),
    )
    base_nodes = collect_subgraph(base_plan.sink_node)
    agg_node = base_nodes.aggregate_nodes[0]
    outer_selector = collect_subgraph(agg_node.parent_node).selector_nodes[0]
    where_node = collect_subgraph(outer_selector.parent_node).where_nodes[0]

    always_apply_where = WhereFilterNode.create(
        parent_node=where_node.parent_node,
        filter_specs=where_node.filter_specs,
        always_apply=True,
    )
    rebuilt_selector = SelectorNode.create(
        parent_node=always_apply_where,
        include_specs=outer_selector.include_specs,
    )
    rebuilt_agg = agg_node.with_new_parents((rebuilt_selector,))
    opt_plan = _make_optimizer(fixture).optimize(
        DataflowPlan(
            plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
            sink_nodes=[rebuilt_agg],
        )
    )
    opt_where_nodes = collect_subgraph(opt_plan.sink_node).where_nodes
    assert len(opt_where_nodes) == 2
    assert all(node.always_apply for node in opt_where_nodes)


def test_unsupported_join_types_and_chain_nodes_fall_back_untouched(
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """FULL_OUTER, CROSS_JOIN, partition time joins, JoinToTimeSpineNode, and SemiAdditiveJoinNode fall back safely."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("trailing_2_months_revenue",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME, "user__home_state_latest"),
    ).query_spec
    base_plan = fixture.dataflow_plan_builder.build_plan(
        query_spec=query_spec,
        optimizations=frozenset((DataflowPlanOptimization.SOURCE_SCAN,)),
    )
    base_nodes = collect_subgraph(base_plan.sink_node)
    agg_node = base_nodes.aggregate_nodes[0]
    outer_selector = collect_subgraph(agg_node.parent_node).selector_nodes[0]
    join_node = base_nodes.join_on_entities_nodes[0]
    orig_target = join_node.join_targets[0]
    orig_granularity = base_nodes.join_over_time_nodes[0].queried_agg_time_dimension_specs[0].time_granularity
    optimizer = _make_optimizer(fixture)

    # Case 1: FULL_OUTER join -> abort entire branch.
    full_outer_join = JoinOnEntitiesNode.create(
        left_node=join_node.left_node,
        join_targets=(
            JoinDescription(
                join_node=orig_target.join_node,
                join_on_entity=orig_target.join_on_entity,
                join_on_partition_dimensions=orig_target.join_on_partition_dimensions,
                join_on_partition_time_dimensions=orig_target.join_on_partition_time_dimensions,
                validity_window=None,
                join_type=SqlJoinType.FULL_OUTER,
            ),
        ),
    )
    sink_full_outer = agg_node.with_new_parents((SelectorNode.create(full_outer_join, outer_selector.include_specs),))
    _assert_not_pre_aggregated(
        sink_full_outer,
        optimizer.optimize(
            DataflowPlan(
                plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
                sink_nodes=[sink_full_outer],
            )
        ).sink_node,
    )

    # Case 2: CROSS_JOIN -> abort entire branch.
    cross_join = JoinOnEntitiesNode.create(
        left_node=join_node.left_node,
        join_targets=(
            JoinDescription(
                join_node=orig_target.join_node,
                join_on_entity=None,
                join_on_partition_dimensions=(),
                join_on_partition_time_dimensions=(),
                validity_window=None,
                join_type=SqlJoinType.CROSS_JOIN,
            ),
        ),
    )
    sink_cross = agg_node.with_new_parents((SelectorNode.create(cross_join, outer_selector.include_specs),))
    _assert_not_pre_aggregated(
        sink_cross,
        optimizer.optimize(
            DataflowPlan(
                plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
                sink_nodes=[sink_cross],
            )
        ).sink_node,
    )

    # Case 3: partition time-dimension join -> target stays post-range (not pushed below JOTR).
    mt_spec = TimeDimensionSpec(
        element_name=METRIC_TIME_ELEMENT_NAME, entity_links=(), time_granularity=orig_granularity
    )
    part_time_join = JoinOnEntitiesNode.create(
        left_node=join_node.left_node,
        join_targets=(
            JoinDescription(
                join_node=orig_target.join_node,
                join_on_entity=orig_target.join_on_entity,
                join_on_partition_dimensions=(),
                join_on_partition_time_dimensions=(
                    PartitionTimeDimensionJoinDescription(
                        start_node_time_dimension_spec=mt_spec,
                        node_to_join_time_dimension_spec=mt_spec,
                    ),
                ),
                validity_window=None,
                join_type=SqlJoinType.LEFT_OUTER,
            ),
        ),
    )
    sink_part_time = agg_node.with_new_parents((SelectorNode.create(part_time_join, outer_selector.include_specs),))
    opt_part_time = optimizer.optimize(
        DataflowPlan(
            plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
            sink_nodes=[sink_part_time],
        )
    )
    opt_jotr = collect_subgraph(opt_part_time.sink_node).join_over_time_nodes[0]
    assert len(collect_subgraph(opt_jotr.parent_node).join_on_entities_nodes) == 0

    # Case 4: SemiAdditiveJoinNode in chain -> abort cleanly.
    semi_additive_node = SemiAdditiveJoinNode.create(
        parent_node=base_nodes.join_over_time_nodes[0],
        entity_references=(),
        time_dimension_spec=mt_spec,
        agg_by_function=AggregationType.MAX,
    )
    sink_semi = agg_node.with_new_parents((SelectorNode.create(semi_additive_node, outer_selector.include_specs),))
    _assert_not_pre_aggregated(
        sink_semi,
        optimizer.optimize(
            DataflowPlan(
                plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
                sink_nodes=[sink_semi],
            )
        ).sink_node,
    )

    # Case 5: JoinToTimeSpineNode (pre-agg offset) in chain -> abort cleanly.
    time_spine_node = JoinToTimeSpineNode.create(
        metric_source_node=base_nodes.join_over_time_nodes[0],
        time_spine_node=base_nodes.join_over_time_nodes[0],
        requested_agg_time_dimension_specs=(mt_spec,),
        join_on_time_dimension_specs=(mt_spec,),
        join_type=SqlJoinType.INNER,
    )
    sink_ts = agg_node.with_new_parents((SelectorNode.create(time_spine_node, outer_selector.include_specs),))
    _assert_not_pre_aggregated(
        sink_ts,
        optimizer.optimize(
            DataflowPlan(
                plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
                sink_nodes=[sink_ts],
            )
        ).sink_node,
    )


def test_non_agg_custom_granularity_retains_base_grain_in_pre_agg(
    caplog: pytest.LogCaptureFixture,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """Grouping by a non-agg custom-granularity time dimension keeps its base grain through pre-agg."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("trailing_2_months_revenue",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME, "user__created_at__alien_day"),
    ).query_spec

    _, opt_plan = _run_optimizer_directly(fixture, query_spec)
    opt_nodes = collect_subgraph(opt_plan.sink_node)
    assert len(opt_nodes.join_over_time_nodes) == 1
    assert len(collect_subgraph(opt_nodes.join_over_time_nodes[0].parent_node).aggregate_nodes) == 1

    _assert_sql_converts_cleanly(caplog, fixture.dataflow_to_sql_converter, opt_plan.sink_node)


def test_real_scd_manifest_cumulative_metric_preserves_day_metric_time_and_converts_cleanly(
    caplog: pytest.LogCaptureFixture,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """On real `SCD_MANIFEST`, SCD join stays post-range and preserves original day-grain `metric_time`."""
    scd_fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SCD_MANIFEST]
    scd_cumulative = PydanticMetric(
        name="bookings_all_time_scd",
        description="Cumulative bookings on SCD manifest",
        type=MetricType.CUMULATIVE,
        type_params=PydanticMetricTypeParams(
            cumulative_type_params=PydanticCumulativeTypeParams(
                metric=PydanticMetricInput(name="bookings"),
            ),
        ),
    )
    lookup, parser, plan_builder, node_output_resolver, converter, resolver = _build_custom_manifest_components(
        base_fixture=scd_fixture,
        extra_metrics=(scd_cumulative,),
    )
    # Query at `booking__ds__day`, `metric_time__month`, and SCD dim `listing__country`:
    # `metric_time__day` is NOT in `queried_agg_time_dimension_specs`, so the optimizer must explicitly
    # preserve fact-side `metric_time__day` through pre-aggregation so the SCD validity window stays at day grain.
    query_spec = parser.parse_and_validate_query(
        metric_names=("bookings_all_time_scd",),
        group_by_names=("booking__ds__day", "metric_time__month", "listing__country"),
    ).query_spec
    base_plan = plan_builder.build_plan(
        query_spec=query_spec,
        optimizations=frozenset((DataflowPlanOptimization.SOURCE_SCAN,)),
    )
    optimizer = CumulativePreAggregationOptimizer(
        semantic_manifest_lookup=lookup,
        node_data_set_resolver=node_output_resolver,
        column_association_resolver=resolver,
    )
    opt_plan = optimizer.optimize(base_plan)
    opt_nodes = collect_subgraph(opt_plan.sink_node)
    assert len(opt_nodes.join_over_time_nodes) == 1
    opt_jotr = opt_nodes.join_over_time_nodes[0]
    # SCD join must NOT be pushed below JoinOverTimeRangeNode, while pre-agg runs below JOTR.
    assert len(collect_subgraph(opt_jotr.parent_node).join_on_entities_nodes) == 0
    below_jotr = collect_subgraph(opt_jotr.parent_node)
    assert len(below_jotr.aggregate_nodes) == 1
    assert len(opt_nodes.join_on_entities_nodes) == 1
    # Verify fact-side `metric_time__day` was preserved in the pre-agg selector even though not queried.
    pre_agg_selector = collect_subgraph(below_jotr.aggregate_nodes[0].parent_node).selector_nodes[0]
    assert any(
        td.element_name == METRIC_TIME_ELEMENT_NAME
        and td.time_granularity is not None
        and td.time_granularity.base_granularity is TimeGranularity.DAY
        for td in pre_agg_selector.include_specs.time_dimension_specs
    )

    _assert_sql_converts_cleanly(caplog, converter, opt_plan.sink_node)


def test_date_diff_columns_volatile_and_homonymous_alias_filters_abort_safely(
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """`date_diff` Var args, DuckDB `COLUMNS(...)`, volatile `random()`, and homonymous measure/entity aliases abort."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]

    for unsafe_where in (
        "DATE_DIFF('day', {{ TimeDimension('user__created_at', 'day') }}, metric_time__day) <= 30",
        "COLUMNS('^revenue$') > 100",
        "{{ Dimension('user__home_state_latest') }} = 'CA' AND random() < 0.5",
        "{{ Dimension('user__home_state_latest') }} = 'CA' AND uniform(0, 100, 42) < 50",
        "{{ Dimension('user__home_state_latest') }} = 'CA' AND randstr(1) < 'V'",
    ):
        query_spec = fixture.query_parser.parse_and_validate_query(
            metric_names=("trailing_2_months_revenue",),
            group_by_names=(METRIC_TIME_ELEMENT_NAME,),
            where_constraints=(PydanticWhereFilter(where_sql_template=unsafe_where),),
        ).query_spec
        base_plan, opt_plan = _run_optimizer_directly(fixture, query_spec)
        _assert_not_pre_aggregated(base_plan.sink_node, opt_plan.sink_node)

    # Sibling filter where `DATE_TRUNC` takes a raw dimension identifier as its first argument must abort cleanly.
    q_date_trunc_sibling = fixture.query_parser.parse_and_validate_query(
        metric_names=("trailing_2_months_revenue",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
        where_constraints=(
            PydanticWhereFilter(where_sql_template="{{ Dimension('user__home_state_latest') }} IS NOT NULL"),
            PydanticWhereFilter(
                where_sql_template="DATE_TRUNC(user__home_state_latest, {{ TimeDimension('metric_time', 'day') }}) >= '2020-03-01'"
            ),
        ),
    ).query_spec
    base_dt, opt_dt = _run_optimizer_directly(fixture, q_date_trunc_sibling)
    _assert_not_pre_aggregated(base_dt.sink_node, opt_dt.sink_node)

    # Homonymous measure + retained SCD join entity (`listing` metric + `listing` entity + pushed filter).
    scd_fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SCD_MANIFEST]
    bookings_simple = next(m for m in scd_fixture.semantic_manifest.metrics if m.name == "bookings")
    listing_simple = copy.deepcopy(bookings_simple)
    listing_simple.name = "listing"
    listing_cumulative = PydanticMetric(
        name="listing_all_time",
        description="Homonymous cumulative metric named `listing`",
        type=MetricType.CUMULATIVE,
        type_params=PydanticMetricTypeParams(
            cumulative_type_params=PydanticCumulativeTypeParams(
                metric=PydanticMetricInput(name="listing"),
            ),
        ),
    )
    lookup, parser, plan_builder, node_output_resolver, _, resolver = _build_custom_manifest_components(
        base_fixture=scd_fixture,
        extra_metrics=(listing_simple, listing_cumulative),
    )
    q_homonymous = parser.parse_and_validate_query(
        metric_names=("listing_all_time",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME, "listing__country"),
        where_constraints=(
            PydanticWhereFilter(where_sql_template="{{ Dimension('user__home_state_latest') }} = 'CA'"),
        ),
    ).query_spec
    base_hom = plan_builder.build_plan(
        query_spec=q_homonymous,
        optimizations=frozenset((DataflowPlanOptimization.SOURCE_SCAN,)),
    )
    opt_hom = CumulativePreAggregationOptimizer(
        semantic_manifest_lookup=lookup,
        node_data_set_resolver=node_output_resolver,
        column_association_resolver=resolver,
    ).optimize(base_hom)
    _assert_not_pre_aggregated(base_hom.sink_node, opt_hom.sink_node)


def test_shared_parent_and_unchanged_branch_preserve_node_identity(
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """Optimizing a plan with one eligible and one ineligible branch preserves exact identity of unchanged nodes."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("trailing_7_days_bookings", "bookers"),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
    ).query_spec
    base_plan, opt_plan = _run_optimizer_directly(fixture, query_spec)

    # CombineAggregatedOutputsNode has 2 branches: eligible SUM (`trailing_7_days_bookings`) and
    # `bookers`, which has no range join. The ineligible branch must keep its exact identity.
    base_combine_parents = base_plan.sink_node.parent_nodes[0].parent_nodes
    opt_combine_parents = opt_plan.sink_node.parent_nodes[0].parent_nodes
    assert len(base_combine_parents) == 2
    assert len(opt_combine_parents) == 2
    assert any(opt_p is base_p for base_p, opt_p in zip(base_combine_parents, opt_combine_parents))
    assert any(opt_p is not base_p for base_p, opt_p in zip(base_combine_parents, opt_combine_parents))


def test_choosing_the_last_day_first_keeps_every_time_limit(
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """The last day is chosen in the calendar, so a limit on the days has to apply there too, or nothing may change."""
    fixture = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("revenue_all_time",),
        where_constraints=(
            PydanticWhereFilter(where_sql_template="{{ TimeDimension('metric_time', 'day') }} <= '2020-01-02'"),
        ),
    ).query_spec
    base_plan, _ = _run_optimizer_directly(fixture, query_spec)
    aggregate_node = collect_subgraph(base_plan.sink_node).aggregate_nodes[0]
    semi_additive_node = aggregate_node.parent_node.parent_nodes[0]

    def range_joins_after_optimizing(*parents: DataflowPlanNode) -> List[JoinOverTimeRangeNode]:
        plan = DataflowPlan(
            plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
            sink_nodes=[CombineAggregatedOutputsNode.create(parents)],
        )
        return collect_subgraph(_make_optimizer(fixture).optimize(plan).sink_node).join_over_time_nodes

    # Two metrics that use the same step: the second visit must not lose the filter.
    shared = range_joins_after_optimizing(aggregate_node, semi_additive_node)
    if [(node.last_time_only, len(node.time_spine_filter_specs)) for node in shared] != [(True, 1)]:
        pytest.fail(f"Expected one range join that keeps the time filter: {shared}")

    # A time range above the range join isn't known to the calendar.
    limited_node = ConstrainTimeRangeNode.create(
        parent_node=semi_additive_node.parent_nodes[0],
        time_range_constraint=TimeRangeConstraint(as_datetime("2020-01-01"), as_datetime("2020-01-10")),
    )
    limited = range_joins_after_optimizing(semi_additive_node.with_new_parents((limited_node,)), aggregate_node)
    if sorted(node.last_time_only for node in limited) != [False, True]:
        pytest.fail(f"Expected only the join without a time range to choose the last day first: {limited}")
