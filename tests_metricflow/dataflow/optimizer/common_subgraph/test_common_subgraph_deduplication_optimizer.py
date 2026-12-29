from __future__ import annotations

import logging
from typing import List, Mapping, Set

import pytest
from metricflow_semantics.dag.id_prefix import StaticIdPrefix
from metricflow_semantics.dag.mf_dag import DagId
from metricflow_semantics.semantic_graph.attribute_resolution.group_by_item_set import GroupByItemSet
from metricflow_semantics.specs.entity_spec import EntitySpec
from metricflow_semantics.specs.group_by_metric_spec import GroupByMetricSpec
from metricflow_semantics.specs.spec_set import InstanceSpecSet
from metricflow_semantics.specs.time_dimension_spec import TimeDimensionSpec
from metricflow_semantics.specs.time_window import TimeWindow
from metricflow_semantics.specs.where_filter.where_filter_spec import WhereFilterSpec
from metricflow_semantics.sql.sql_bind_parameters import SqlBindParameterSet
from metricflow_semantics.sql.sql_exprs import (
    SqlAggregateFunctionExpression,
    SqlColumnReference,
    SqlColumnReferenceExpression,
    SqlComparison,
    SqlComparisonExpression,
    SqlFunction,
    SqlIntegerExpression,
    SqlStringExpression,
)
from metricflow_semantics.sql.sql_join_type import SqlJoinType
from metricflow_semantics.sql.sql_table import SqlTable
from metricflow_semantics.time.granularity import ExpandedTimeGranularity
from typing_extensions import override

from metricflow.dataflow.dataflow_plan import DataflowPlan, DataflowPlanNode
from metricflow.dataflow.dataflow_plan_analyzer import DataflowPlanAnalyzer
from metricflow.dataflow.dataflow_plan_visitor import DataflowPlanNodeVisitorWithDefaultHandler
from metricflow.dataflow.nodes.add_generated_uuid import AddGeneratedUuidColumnNode
from metricflow.dataflow.nodes.aggregate_simple_metric_inputs import AggregateSimpleMetricInputsNode
from metricflow.dataflow.nodes.alias_specs import AliasSpecsNode, SpecToAlias
from metricflow.dataflow.nodes.combine_aggregated_outputs import CombineAggregatedOutputsNode
from metricflow.dataflow.nodes.filter_elements import SelectorNode
from metricflow.dataflow.nodes.join_to_base import JoinDescription, JoinOnEntitiesNode
from metricflow.dataflow.nodes.offset_base_grain_by_custom_grain import OffsetBaseGrainByCustomGrainNode
from metricflow.dataflow.nodes.offset_custom_granularity import OffsetCustomGranularityNode
from metricflow.dataflow.nodes.where_filter import WhereFilterNode
from metricflow.dataflow.nodes.window_reaggregation_node import WindowReaggregationNode
from metricflow.dataflow.optimizer.common_subgraph.common_subgraph_deduplication_optimizer import (
    CommonSubgraphDeduplicationOptimizer,
)
from metricflow.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from metricflow.protocols.sql_client import SqlEngine
from metricflow.sql.optimizer.column_pruning.column_pruner import SqlColumnPrunerOptimizer
from metricflow.sql.optimizer.column_pruning.cte_mapping_lookup_builder import SqlCteAliasMappingLookupBuilderVisitor
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow.sql.render.duckdb_renderer import DuckDbSqlPlanRenderer
from metricflow.sql.sql_cte_node import SqlCteNode
from metricflow.sql.sql_plan import SqlSelectColumn
from metricflow.sql.sql_select_node import SqlJoinDescription, SqlSelectStatementNode
from metricflow.sql.sql_table_node import SqlTableNode
from metricflow_semantic_interfaces.implementations.filters.where_filter import PydanticWhereFilter
from metricflow_semantic_interfaces.naming.keywords import METRIC_TIME_ELEMENT_NAME
from metricflow_semantic_interfaces.references import EntityReference
from metricflow_semantic_interfaces.test_utils import as_datetime
from metricflow_semantic_interfaces.type_enums.time_granularity import TimeGranularity
from tests_metricflow.fixtures.manifest_fixtures import MetricFlowEngineTestFixture, SemanticManifestSetup

logger = logging.getLogger(__name__)


class _UniqueNodeCollector(DataflowPlanNodeVisitorWithDefaultHandler[None]):
    """Collects typed unique nodes in a `DataflowPlan` subgraph without `isinstance()`."""

    def __init__(self) -> None:
        self.aggregate_nodes: List[AggregateSimpleMetricInputsNode] = []
        self.where_nodes: List[WhereFilterNode] = []
        self.uuid_nodes: List[AddGeneratedUuidColumnNode] = []
        self.window_reagg_nodes: List[WindowReaggregationNode] = []
        self._visited: Set[DataflowPlanNode] = set()

    @override
    def _default_handler(self, node: DataflowPlanNode) -> None:
        if node in self._visited:
            return
        self._visited.add(node)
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
    def visit_where_constraint_node(self, node: WhereFilterNode) -> None:
        if node in self._visited:
            return
        self._visited.add(node)
        self.where_nodes.append(node)
        for parent in node.parent_nodes:
            parent.accept(self)

    @override
    def visit_add_generated_uuid_column_node(self, node: AddGeneratedUuidColumnNode) -> None:
        if node in self._visited:
            return
        self._visited.add(node)
        self.uuid_nodes.append(node)
        for parent in node.parent_nodes:
            parent.accept(self)

    @override
    def visit_window_reaggregation_node(self, node: WindowReaggregationNode) -> None:
        if node in self._visited:
            return
        self._visited.add(node)
        self.window_reagg_nodes.append(node)
        for parent in node.parent_nodes:
            parent.accept(self)


def _collect(node: DataflowPlanNode) -> _UniqueNodeCollector:
    collector = _UniqueNodeCollector()
    node.accept(collector)
    return collector


def test_unconstrained_pop_deduplicates_aggregation_into_single_shared_cte(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
) -> None:
    """Unconstrained PoP (`bookings_growth_2_weeks`) shares one `AggregateSimpleMetricInputsNode` (3 -> 2 GROUP BYs)."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("bookings_growth_2_weeks",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
    ).query_spec

    base_plan = fixture.dataflow_plan_builder.build_plan(
        query_spec=query_spec,
        optimizations=frozenset((DataflowPlanOptimization.SOURCE_SCAN,)),
    )
    opt_plan = CommonSubgraphDeduplicationOptimizer().optimize(base_plan)

    assert len(_collect(base_plan.sink_node).aggregate_nodes) == 2
    assert len(_collect(opt_plan.sink_node).aggregate_nodes) == 1

    common_branches = DataflowPlanAnalyzer.find_common_branches(opt_plan)
    shared_agg = _collect(opt_plan.sink_node).aggregate_nodes[0]
    assert shared_agg in common_branches

    # Render both at O5 and verify SQL drops from 3 GROUP BYs to 2 (1 shared `am_*_cte` GROUP BY + 1 outer combine).
    renderer = DuckDbSqlPlanRenderer()
    sql_before = renderer.render_sql_plan(
        fixture.dataflow_to_sql_converter.convert_to_sql_plan(
            sql_engine_type=SqlEngine.DUCKDB,
            dataflow_plan_node=base_plan.sink_node,
            optimization_level=SqlOptimizationLevel.O5,
        ).sql_plan
    ).sql
    sql_after = renderer.render_sql_plan(
        fixture.dataflow_to_sql_converter.convert_to_sql_plan(
            sql_engine_type=SqlEngine.DUCKDB,
            dataflow_plan_node=opt_plan.sink_node,
            optimization_level=SqlOptimizationLevel.O5,
        ).sql_plan
    ).sql

    assert sql_before.upper().count("GROUP BY") == 3
    assert sql_after.upper().count("GROUP BY") == 2
    assert f"{shared_agg.node_id.id_str}_cte" in sql_after


def test_multi_offset_pop_shares_single_aggregation_across_both_offset_branches(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
) -> None:
    """Two offset branches over the same base metric (`bookings_month_start_compared_to_1_month_prior`) share 1 agg."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("bookings_month_start_compared_to_1_month_prior",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
    ).query_spec

    base_plan = fixture.dataflow_plan_builder.build_plan(
        query_spec=query_spec,
        optimizations=frozenset((DataflowPlanOptimization.SOURCE_SCAN,)),
    )
    opt_plan = CommonSubgraphDeduplicationOptimizer().optimize(base_plan)

    assert len(_collect(base_plan.sink_node).aggregate_nodes) == 2
    assert len(_collect(opt_plan.sink_node).aggregate_nodes) == 1


def test_time_constrained_pop_runs_cleanly_without_merging_distinct_time_constraints(
    caplog: pytest.LogCaptureFixture,
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
) -> None:
    """Time-constrained PoP keeps differing `ConstrainTimeRangeNode` branches separate and converts cleanly at O5."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("bookings_growth_2_weeks",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
        time_constraint_start=as_datetime("2020-01-15"),
        time_constraint_end=as_datetime("2020-01-31"),
    ).query_spec

    base_plan = fixture.dataflow_plan_builder.build_plan(
        query_spec=query_spec,
        optimizations=frozenset((DataflowPlanOptimization.SOURCE_SCAN,)),
    )
    opt_plan = CommonSubgraphDeduplicationOptimizer().optimize(base_plan)

    # Un-offset branch has ConstrainTimeRangeNode while offset branch does not -> 2 distinct aggregate nodes remain.
    assert len(_collect(opt_plan.sink_node).aggregate_nodes) == 2
    with caplog.at_level(logging.ERROR):
        fixture.dataflow_to_sql_converter.convert_to_sql_plan(
            sql_engine_type=SqlEngine.DUCKDB,
            dataflow_plan_node=opt_plan.sink_node,
            optimization_level=SqlOptimizationLevel.O5,
        )
    assert not [rec.getMessage() for rec in caplog.records if rec.levelno >= logging.ERROR]


def test_join_on_entities_node_join_type_distinction_and_positive_merge(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
) -> None:
    """Regression: `JoinOnEntitiesNode` keeps INNER vs LEFT_OUTER distinct while merging identical LEFT_OUTER joins."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    left_source = fixture.read_node_mapping["bookings_source"]
    right_source = fixture.read_node_mapping["users_latest"]
    entity_ref = EntityReference(element_name="user")

    left_join_1 = JoinOnEntitiesNode.create(
        left_node=left_source,
        join_targets=(
            JoinDescription(
                join_node=right_source,
                join_on_entity=entity_ref,
                join_on_partition_dimensions=(),
                join_on_partition_time_dimensions=(),
                validity_window=None,
                join_type=SqlJoinType.LEFT_OUTER,
            ),
        ),
    )
    left_join_2 = JoinOnEntitiesNode.create(
        left_node=left_source,
        join_targets=(
            JoinDescription(
                join_node=right_source,
                join_on_entity=entity_ref,
                join_on_partition_dimensions=(),
                join_on_partition_time_dimensions=(),
                validity_window=None,
                join_type=SqlJoinType.LEFT_OUTER,
            ),
        ),
    )
    inner_join = JoinOnEntitiesNode.create(
        left_node=left_source,
        join_targets=(
            JoinDescription(
                join_node=right_source,
                join_on_entity=entity_ref,
                join_on_partition_dimensions=(),
                join_on_partition_time_dimensions=(),
                validity_window=None,
                join_type=SqlJoinType.INNER,
            ),
        ),
    )

    assert not left_join_1.functionally_identical(inner_join)
    assert left_join_1.functionally_identical(left_join_2)

    plan = DataflowPlan(
        plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
        sink_nodes=[CombineAggregatedOutputsNode.create(parent_nodes=(left_join_1, inner_join, left_join_2))],
    )
    opt_plan = CommonSubgraphDeduplicationOptimizer().optimize(plan)
    p0, p1, p2 = opt_plan.sink_node.parent_nodes
    assert p0 is not p1
    assert p0 is p2


def test_where_filter_node_distinguishes_linkable_specs_bind_params_always_apply_and_volatile_sql(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
) -> None:
    """`WhereFilterNode` distinguishes linkable_specs, bind_parameters, always_apply, and skips volatile SQL."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    source = fixture.read_node_mapping["bookings_source"]

    filtered_plan = fixture.dataflow_plan_builder.build_plan(
        query_spec=fixture.query_parser.parse_and_validate_query(
            metric_names=("bookings",),
            group_by_names=(METRIC_TIME_ELEMENT_NAME,),
            where_constraints=(
                PydanticWhereFilter(where_sql_template="{{ Dimension('booking__is_instant') }} = true"),
            ),
        ).query_spec,
        optimizations=frozenset((DataflowPlanOptimization.SOURCE_SCAN,)),
    )
    real_filter_spec = _collect(filtered_plan.sink_node).where_nodes[0].filter_specs[0]
    empty_element_spec = WhereFilterSpec(
        where_sql=real_filter_spec.where_sql,
        bind_parameters=real_filter_spec.bind_parameters,
        element_set=GroupByItemSet(),
    )
    bound_param_spec = WhereFilterSpec(
        where_sql=real_filter_spec.where_sql,
        bind_parameters=SqlBindParameterSet.create_from_dict({"p0": "1"}),
        element_set=GroupByItemSet(),
    )

    wf_empty = WhereFilterNode.create(parent_node=source, filter_specs=[empty_element_spec], always_apply=False)
    wf_non_empty = WhereFilterNode.create(parent_node=source, filter_specs=(real_filter_spec,), always_apply=False)
    wf_bound = WhereFilterNode.create(parent_node=source, filter_specs=(bound_param_spec,), always_apply=False)
    wf_always = WhereFilterNode.create(parent_node=source, filter_specs=(empty_element_spec,), always_apply=True)
    wf_same_tuple = WhereFilterNode.create(parent_node=source, filter_specs=(empty_element_spec,), always_apply=False)

    assert not wf_empty.functionally_identical(wf_non_empty)
    assert not wf_empty.functionally_identical(wf_bound)
    assert not wf_empty.functionally_identical(wf_always)
    # List vs tuple `filter_specs` normalized to tuple -> functionally identical and deduplicated.
    assert wf_empty.functionally_identical(wf_same_tuple)

    # Volatile / qualified / named-function / non-ISO-temporal-cast SQL filters must NOT be merged even when
    # textually identical, nor should downstream consumers above them be merged.
    for volatile_sql in (
        "nextval('calls') <= 1000000",
        "calls.NEXTVAL <= 1000",
        "round(booking_value) <= 10",
        "mod(1, 2) <= 62",
        '"date_to_date_str"(1) = 1',
        '"and"(1, 2) <= 3',
        "IF(is_instant, 1, 0) = 1",
        "IIF(is_instant, 1, 0) = 1",
        "LIKE(user__country, 'U%')",
        "random() < 0.5",
        "CAST('now' AS TIMESTAMP) > ds",
        "CAST(('now') AS TIMESTAMP) > ds",
        "CAST(ds AS TIMESTAMP) > ds",
    ):
        volatile_spec = WhereFilterSpec(
            where_sql=volatile_sql,
            bind_parameters=SqlBindParameterSet(),
            element_set=GroupByItemSet(),
        )
        wf_vol_1 = WhereFilterNode.create(parent_node=source, filter_specs=(volatile_spec,), always_apply=False)
        wf_vol_2 = WhereFilterNode.create(parent_node=source, filter_specs=(volatile_spec,), always_apply=False)
        sel_vol_1 = SelectorNode.create(parent_node=wf_vol_1, include_specs=InstanceSpecSet())
        sel_vol_2 = SelectorNode.create(parent_node=wf_vol_2, include_specs=InstanceSpecSet())
        opt_vol = CommonSubgraphDeduplicationOptimizer().optimize(
            DataflowPlan(
                plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
                sink_nodes=[CombineAggregatedOutputsNode.create(parent_nodes=(sel_vol_1, sel_vol_2))],
            )
        )
        assert opt_vol.sink_node.parent_nodes[0] is not opt_vol.sink_node.parent_nodes[1], volatile_sql
        assert (
            opt_vol.sink_node.parent_nodes[0].parent_nodes[0] is not opt_vol.sink_node.parent_nodes[1].parent_nodes[0]
        ), volatile_sql

    # Deterministic static ISO temporal cast and CASE WHEN expression must still deduplicate cleanly.
    safe_cast_spec = WhereFilterSpec(
        where_sql="CAST('2020-01-01' AS DATE) <= ds AND CASE WHEN is_instant THEN 1 ELSE 0 END = 1",
        bind_parameters=SqlBindParameterSet(),
        element_set=GroupByItemSet(),
    )
    wf_safe_1 = WhereFilterNode.create(parent_node=source, filter_specs=(safe_cast_spec,), always_apply=False)
    wf_safe_2 = WhereFilterNode.create(parent_node=source, filter_specs=(safe_cast_spec,), always_apply=False)
    opt_safe = CommonSubgraphDeduplicationOptimizer().optimize(
        DataflowPlan(
            plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
            sink_nodes=[CombineAggregatedOutputsNode.create(parent_nodes=(wf_safe_1, wf_safe_2))],
        )
    )
    assert opt_safe.sink_node.parent_nodes[0] is opt_safe.sink_node.parent_nodes[1]

    plan = DataflowPlan(
        plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
        sink_nodes=[
            CombineAggregatedOutputsNode.create(
                parent_nodes=(wf_empty, wf_non_empty, wf_bound, wf_always, wf_same_tuple)
            )
        ],
    )
    opt_plan = CommonSubgraphDeduplicationOptimizer().optimize(plan)
    p0, p1, p2, p3, p4 = opt_plan.sink_node.parent_nodes
    assert p0 is not p1
    assert p0 is not p2
    assert p0 is not p3
    assert p0 is p4


def test_group_by_metric_spec_equality_distinguishes_subquery_entity_links(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
) -> None:
    """Regression: `GroupByMetricSpec.__eq__` includes `metric_subquery_entity_links` so distinct columns never merge."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    source = fixture.read_node_mapping["bookings_source"]
    listing_ref = EntityReference(element_name="listing")
    user_ref = EntityReference(element_name="user")

    spec_short = GroupByMetricSpec(
        element_name="views",
        entity_links=(listing_ref,),
        metric_subquery_entity_links=(listing_ref,),
    )
    spec_deep = GroupByMetricSpec(
        element_name="views",
        entity_links=(listing_ref,),
        metric_subquery_entity_links=(user_ref, listing_ref),
    )
    assert spec_short != spec_deep
    assert spec_short.dunder_name != spec_deep.dunder_name

    alias_1 = AliasSpecsNode.create(
        parent_node=source,
        change_specs=(SpecToAlias(input_spec=spec_short, output_spec=spec_short),),
    )
    alias_2 = AliasSpecsNode.create(
        parent_node=source,
        change_specs=(SpecToAlias(input_spec=spec_short, output_spec=spec_deep),),
    )
    opt_plan = CommonSubgraphDeduplicationOptimizer().optimize(
        DataflowPlan(
            plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
            sink_nodes=[CombineAggregatedOutputsNode.create(parent_nodes=(alias_1, alias_2))],
        )
    )
    assert opt_plan.sink_node.parent_nodes[0] is not opt_plan.sink_node.parent_nodes[1]


def test_window_reaggregation_node_normalizes_sequence_and_stays_distinct_above_compute_metrics(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
) -> None:
    """`WindowReaggregationNode` normalizes list/tuple `partition_by_specs` and stays distinct above `ComputeMetricsNode`."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("trailing_2_months_revenue",),
        group_by_names=("metric_time__year",),
    ).query_spec
    base_plan = fixture.dataflow_plan_builder.build_plan(
        query_spec=query_spec,
        optimizations=frozenset((DataflowPlanOptimization.SOURCE_SCAN,)),
    )
    orig_win = _collect(base_plan.sink_node).window_reagg_nodes[0]
    cm_parent = orig_win.parent_node
    win_from_tuple = WindowReaggregationNode(
        parent_nodes=(cm_parent,),
        metric_spec=orig_win.metric_spec,
        order_by_spec=orig_win.order_by_spec,
        partition_by_specs=tuple(orig_win.partition_by_specs),
    )
    win_from_list = WindowReaggregationNode.create(
        parent_node=orig_win.parent_node,  # type: ignore[arg-type]
        metric_spec=orig_win.metric_spec,
        order_by_spec=orig_win.order_by_spec,
        partition_by_specs=list(orig_win.partition_by_specs),
    )
    assert win_from_tuple.functionally_identical(win_from_list)
    opt_plan = CommonSubgraphDeduplicationOptimizer().optimize(
        DataflowPlan(
            plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
            sink_nodes=[CombineAggregatedOutputsNode.create(parent_nodes=(win_from_tuple, win_from_list))],
        )
    )
    # `ComputeMetricsNode` parent is non-shareable so `WindowReaggregationNode` above it is not merged.
    assert opt_plan.sink_node.parent_nodes[0] is not opt_plan.sink_node.parent_nodes[1]


def test_excluded_and_already_shared_nodes_never_promote_into_nested_or_uuid_ctes(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
) -> None:
    """Both distinct and ALREADY-shared UUID / custom-grain offset nodes stay excluded from dedup AND CTE promotion."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    source = fixture.read_node_mapping["bookings_source"]

    # 1. Distinct AddGeneratedUuidColumnNodes stay distinct, AND an already-shared one is excluded by analyzer.
    u1 = AddGeneratedUuidColumnNode.create(parent_node=source)
    u2 = AddGeneratedUuidColumnNode.create(parent_node=source)
    opt_uuid = CommonSubgraphDeduplicationOptimizer().optimize(
        DataflowPlan(
            plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
            sink_nodes=[CombineAggregatedOutputsNode.create(parent_nodes=(u1, u2))],
        )
    )
    assert opt_uuid.sink_node.parent_nodes[0] is not opt_uuid.sink_node.parent_nodes[1]

    # Already-shared UUID node (duplicate parent slot) must NOT be promoted by DataflowPlanAnalyzer!
    shared_uuid_plan = DataflowPlan(
        plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
        sink_nodes=[CombineAggregatedOutputsNode.create(parent_nodes=(u1, u1))],
    )
    assert u1 not in DataflowPlanAnalyzer.find_common_branches(shared_uuid_plan)

    # 2. Already-shared OffsetCustomGranularityNode AND consumers above it are NOT promoted into CTEs!
    alien_gran = ExpandedTimeGranularity(name="alien_day", base_granularity=TimeGranularity.DAY)
    alien_spec = TimeDimensionSpec(element_name=METRIC_TIME_ELEMENT_NAME, entity_links=(), time_granularity=alien_gran)
    custom_window = TimeWindow(count=1, granularity="alien_day")
    oc_shared = OffsetCustomGranularityNode.create(
        time_spine_node=source,
        offset_window=custom_window,
        required_time_spine_specs=[alien_spec],
    )
    sel_above_oc_1 = SelectorNode.create(parent_node=oc_shared, include_specs=InstanceSpecSet())
    sel_above_oc_2 = SelectorNode.create(parent_node=oc_shared, include_specs=InstanceSpecSet())
    oc_plan = CommonSubgraphDeduplicationOptimizer().optimize(
        DataflowPlan(
            plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
            sink_nodes=[CombineAggregatedOutputsNode.create(parent_nodes=(sel_above_oc_1, sel_above_oc_2))],
        )
    )
    # Consumers above `oc_shared` must NOT be merged, and analyzer must NOT promote `oc_shared`.
    assert oc_plan.sink_node.parent_nodes[0] is not oc_plan.sink_node.parent_nodes[1]
    oc_common = DataflowPlanAnalyzer.find_common_branches(oc_plan)
    assert oc_shared not in oc_common
    assert oc_plan.sink_node.parent_nodes[0] not in oc_common

    # 3. Distinct & already-shared OffsetBaseGrainByCustomGrainNode
    day_spec = TimeDimensionSpec(
        element_name=METRIC_TIME_ELEMENT_NAME,
        entity_links=(),
        time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.DAY),
    )
    ob1 = OffsetBaseGrainByCustomGrainNode.create(
        time_spine_node=source,
        offset_window=custom_window,
        required_time_spine_specs=[day_spec],
    )
    ob2 = OffsetBaseGrainByCustomGrainNode.create(
        time_spine_node=source,
        offset_window=custom_window,
        required_time_spine_specs=(day_spec,),
    )
    opt_ob = CommonSubgraphDeduplicationOptimizer().optimize(
        DataflowPlan(
            plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
            sink_nodes=[CombineAggregatedOutputsNode.create(parent_nodes=(ob1, ob2))],
        )
    )
    assert opt_ob.sink_node.parent_nodes[0] is not opt_ob.sink_node.parent_nodes[1]
    assert ob1 not in DataflowPlanAnalyzer.find_common_branches(
        DataflowPlan(
            plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
            sink_nodes=[CombineAggregatedOutputsNode.create(parent_nodes=(ob1, ob1))],
        )
    )

    # 4. Positive duplicate parent slot (`CombineAggregatedOutputsNode((X, X))`) on eligible node IS detected,
    # and a shared node ABOVE a UUID node (e.g. a computed conversion metric reused by a derived metric)
    # remains eligible for CTE sharing (preserving default `main` behavior).
    sel_eligible = SelectorNode.create(parent_node=source, include_specs=InstanceSpecSet())
    dup_parent_plan = DataflowPlan(
        plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
        sink_nodes=[CombineAggregatedOutputsNode.create(parent_nodes=(sel_eligible, sel_eligible))],
    )
    assert sel_eligible in DataflowPlanAnalyzer.find_common_branches(dup_parent_plan)

    shared_above_uuid = SelectorNode.create(parent_node=u1, include_specs=InstanceSpecSet())
    shared_conversion_plan = DataflowPlan(
        plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
        sink_nodes=[CombineAggregatedOutputsNode.create(parent_nodes=(shared_above_uuid, shared_above_uuid))],
    )
    assert shared_above_uuid in DataflowPlanAnalyzer.find_common_branches(shared_conversion_plan)


def test_deep_diamond_dag_linear_traversal_debug_logging_and_column_pruner_semantics(
    caplog: pytest.LogCaptureFixture,
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
) -> None:
    """Verifies O(V+E) behavior on 25-layer diamonds with DEBUG logging, true 2^25 SQL CTE paths, and empty-first CTEs."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    base_node: DataflowPlanNode = fixture.read_node_mapping["bookings_source"]

    # Build a 25-layer diamond DataflowPlan (2^25 = 33.5M paths if unmemoized!).
    layers = 25
    current: DataflowPlanNode = base_node
    for _ in range(layers):
        left = SelectorNode.create(
            parent_node=current,
            include_specs=InstanceSpecSet(entity_specs=(EntitySpec(element_name="listing", entity_links=()),)),
        )
        right = SelectorNode.create(
            parent_node=current,
            include_specs=InstanceSpecSet(entity_specs=(EntitySpec(element_name="user", entity_links=()),)),
        )
        current = CombineAggregatedOutputsNode.create(parent_nodes=(left, right))

    plan = DataflowPlan(
        plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
        sink_nodes=[current],
    )

    # Run through both the optimizer AND DataflowPlanBuilder._optimize_plan with DEBUG logging formatted
    # to prove debug formatting stays O(V + E) across the full production pipeline.
    from metricflow.dataflow.builder.dataflow_plan_builder import DataflowPlanOptionSet

    with caplog.at_level(logging.DEBUG):
        opt_plan = fixture.dataflow_plan_builder._optimize_plan(
            plan=plan,
            option_set=DataflowPlanOptionSet(
                output_group_by_metric_instances=False,
                optimizations=frozenset((DataflowPlanOptimization.COMMON_SUBGRAPH_DEDUPLICATION,)),
            ),
        )
        formatted_messages = [rec.getMessage() for rec in caplog.records]
    assert all(len(msg) < 2000 for msg in formatted_messages)
    assert opt_plan.node_count == 1 + 3 * layers
    assert len(opt_plan.source_semantic_models) == 1
    assert len(DataflowPlanAnalyzer.find_common_branches(opt_plan)) == layers

    # Build a 25-layer diamond SQL CTE chain where EVERY layer references BOTH `l.col_a` AND `r.col_a`
    # (via `ON l.col_a = r.col_a`), creating 2^25 = 33.5M paths if `visit_cte_node` is not memoized!
    cte_nodes: List[SqlCteNode] = []
    base_table = SqlTableNode.create(SqlTable(schema_name="demo", table_name="fct_base"))
    cte_0 = SqlCteNode.create(
        select_statement=SqlSelectStatementNode.create(
            description="cte_0",
            select_columns=(
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(SqlColumnReference("src", "col_a")),
                    column_alias="col_a",
                ),
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(SqlColumnReference("src", "col_b")),
                    column_alias="col_b",
                ),
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(SqlColumnReference("src", "unused_col")),
                    column_alias="unused_col",
                ),
            ),
            from_source=base_table,
            from_source_alias="src",
        ),
        cte_alias="cte_0",
    )
    cte_nodes.append(cte_0)
    for i in range(1, layers + 1):
        prev_alias = f"cte_{i - 1}"
        cte_i = SqlCteNode.create(
            select_statement=SqlSelectStatementNode.create(
                description=f"cte_{i}",
                select_columns=(
                    SqlSelectColumn(
                        expr=SqlColumnReferenceExpression.create(SqlColumnReference("l", "col_a")),
                        column_alias="col_a",
                    ),
                    SqlSelectColumn(
                        expr=SqlColumnReferenceExpression.create(SqlColumnReference("r", "col_b")),
                        column_alias="col_b",
                    ),
                ),
                from_source=SqlTableNode.create(SqlTable(schema_name=None, table_name=prev_alias)),
                from_source_alias="l",
                join_descs=(
                    SqlJoinDescription(
                        right_source=SqlTableNode.create(SqlTable(schema_name=None, table_name=prev_alias)),
                        right_source_alias="r",
                        on_condition=SqlComparisonExpression.create(
                            left_expr=SqlColumnReferenceExpression.create(SqlColumnReference("l", "col_a")),
                            comparison=SqlComparison.EQUALS,
                            right_expr=SqlColumnReferenceExpression.create(SqlColumnReference("r", "col_a")),
                        ),
                        join_type=SqlJoinType.INNER,
                    ),
                ),
            ),
            cte_alias=f"cte_{i}",
        )
        cte_nodes.append(cte_i)

    top_select = SqlSelectStatementNode.create(
        description="top",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("t", "col_a")),
                column_alias="col_a",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("t", "col_b")),
                column_alias="col_b",
            ),
        ),
        from_source=SqlTableNode.create(SqlTable(schema_name=None, table_name=f"cte_{layers}")),
        from_source_alias="t",
        cte_sources=tuple(cte_nodes),
    )

    # Verify SqlCteAliasMappingLookupBuilderVisitor reuses the immutable mapping across inner CTE SELECTs (O(V) space).
    mapping_builder = SqlCteAliasMappingLookupBuilderVisitor()
    top_select.accept(mapping_builder)
    unique_mappings = set()
    for cte in cte_nodes:
        cte_stmt = cte.select_statement.as_select_node
        assert cte_stmt is not None
        unique_mappings.add(id(mapping_builder.cte_alias_mapping_lookup.get_cte_alias_mapping(cte_stmt)))
    assert len(unique_mappings) == 1

    # Prune and assert both `col_a` and `col_b` are retained on `cte_0` while `unused_col` is pruned.
    pruned = SqlColumnPrunerOptimizer().optimize(top_select)
    pruned_select = pruned.as_select_node
    assert pruned_select is not None
    pruned_cte_0_stmt = pruned_select.cte_sources[0].select_statement.as_select_node
    assert pruned_cte_0_stmt is not None
    pruned_cte_0_cols = tuple(c.column_alias for c in pruned_cte_0_stmt.select_columns)
    assert pruned_cte_0_cols == ("col_a", "col_b")

    # Separate-SELECT empty-first, non-empty-second CTE reference must not raise RuntimeError.
    shared_cte = SqlCteNode.create(
        select_statement=SqlSelectStatementNode.create(
            description="shared",
            select_columns=(
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(SqlColumnReference("s", "col_a")),
                    column_alias="col_a",
                ),
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(SqlColumnReference("s", "col_b")),
                    column_alias="col_b",
                ),
            ),
            from_source=base_table,
            from_source_alias="s",
        ),
        cte_alias="shared_cte",
    )
    empty_branch = SqlSelectStatementNode.create(
        description="empty_branch",
        select_columns=(SqlSelectColumn(expr=SqlIntegerExpression.create(1), column_alias="one"),),
        from_source=SqlTableNode.create(SqlTable(schema_name=None, table_name="shared_cte")),
        from_source_alias="empty_ref",
    )
    non_empty_branch = SqlSelectStatementNode.create(
        description="non_empty_branch",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("non_empty_ref", "col_b")),
                column_alias="col_b",
            ),
        ),
        from_source=SqlTableNode.create(SqlTable(schema_name=None, table_name="shared_cte")),
        from_source_alias="non_empty_ref",
    )
    empty_first_top = SqlSelectStatementNode.create(
        description="empty_first_separate_selects",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("b1", "one")),
                column_alias="one",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("b2", "col_b")),
                column_alias="col_b",
            ),
        ),
        from_source=empty_branch,
        from_source_alias="b1",
        join_descs=(
            SqlJoinDescription(
                right_source=non_empty_branch,
                right_source_alias="b2",
                on_condition=None,
                join_type=SqlJoinType.CROSS_JOIN,
            ),
        ),
        cte_sources=(shared_cte,),
    )
    caplog.clear()
    with caplog.at_level(logging.ERROR):
        pruned_empty_first = SqlColumnPrunerOptimizer().optimize(empty_first_top).as_select_node
    assert not [rec.getMessage() for rec in caplog.records if rec.levelno >= logging.ERROR]
    assert pruned_empty_first is not None
    pruned_shared_stmt = pruned_empty_first.cte_sources[0].select_statement.as_select_node
    assert pruned_shared_stmt is not None
    assert tuple(c.column_alias for c in pruned_shared_stmt.select_columns) == ("col_b",)

    # Genuinely column-free CTE containing a global aggregate (`SELECT 1, SUM(s.b)`) must retain ALL columns
    # so cardinality (1 row vs N rows) is preserved!
    global_agg_cte = SqlCteNode.create(
        select_statement=SqlSelectStatementNode.create(
            description="global_agg_cte",
            select_columns=(
                SqlSelectColumn(expr=SqlIntegerExpression.create(1), column_alias="marker"),
                SqlSelectColumn(
                    expr=SqlAggregateFunctionExpression.create(
                        sql_function=SqlFunction.SUM,
                        sql_function_args=(SqlColumnReferenceExpression.create(SqlColumnReference("s", "b")),),
                    ),
                    column_alias="total",
                ),
            ),
            from_source=base_table,
            from_source_alias="s",
        ),
        cte_alias="global_agg_cte",
    )
    global_agg_top = SqlSelectStatementNode.create(
        description="global_agg_top",
        select_columns=(SqlSelectColumn(expr=SqlIntegerExpression.create(1), column_alias="result"),),
        from_source=SqlTableNode.create(SqlTable(schema_name=None, table_name="global_agg_cte")),
        from_source_alias="g",
        cte_sources=(global_agg_cte,),
    )
    pruned_global_agg = SqlColumnPrunerOptimizer().optimize(global_agg_top).as_select_node
    assert pruned_global_agg is not None
    pruned_global_stmt = pruned_global_agg.cte_sources[0].select_statement.as_select_node
    assert pruned_global_stmt is not None
    assert tuple(c.column_alias for c in pruned_global_stmt.select_columns) == ("marker", "total")

    # Mixed consumers on an ungrouped aggregate CTE (one requesting 0 columns, one requesting only non-aggregate
    # `marker`) must still retain an aggregate column (`total`) so cardinality stays 1 row instead of N rows.
    mixed_empty_branch = SqlSelectStatementNode.create(
        description="mixed_empty_branch",
        select_columns=(SqlSelectColumn(expr=SqlIntegerExpression.create(1), column_alias="one"),),
        from_source=SqlTableNode.create(SqlTable(schema_name=None, table_name="global_agg_cte")),
        from_source_alias="g1",
    )
    mixed_marker_branch = SqlSelectStatementNode.create(
        description="mixed_marker_branch",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("g2", "marker")),
                column_alias="marker",
            ),
        ),
        from_source=SqlTableNode.create(SqlTable(schema_name=None, table_name="global_agg_cte")),
        from_source_alias="g2",
    )
    mixed_global_agg_top = SqlSelectStatementNode.create(
        description="mixed_global_agg_top",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("b1", "one")),
                column_alias="one",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("b2", "marker")),
                column_alias="marker",
            ),
        ),
        from_source=mixed_empty_branch,
        from_source_alias="b1",
        join_descs=(
            SqlJoinDescription(
                right_source=mixed_marker_branch,
                right_source_alias="b2",
                on_condition=None,
                join_type=SqlJoinType.CROSS_JOIN,
            ),
        ),
        cte_sources=(global_agg_cte,),
    )
    pruned_mixed_global = SqlColumnPrunerOptimizer().optimize(mixed_global_agg_top).as_select_node
    assert pruned_mixed_global is not None
    pruned_mixed_stmt = pruned_mixed_global.cte_sources[0].select_statement.as_select_node
    assert pruned_mixed_stmt is not None
    assert tuple(c.column_alias for c in pruned_mixed_stmt.select_columns) == ("marker", "total")

    # Opaque `SqlStringExpression` (`used_columns=None`) reading a CTE must retain ALL columns of the CTE!
    opaque_top = SqlSelectStatementNode.create(
        description="opaque_top",
        select_columns=(
            SqlSelectColumn(
                expr=SqlStringExpression.create(sql_expr="t.col_b + 1", used_columns=None),
                column_alias="result",
            ),
        ),
        from_source=SqlTableNode.create(SqlTable(schema_name=None, table_name="shared_cte")),
        from_source_alias="t",
        cte_sources=(shared_cte,),
    )
    pruned_opaque = SqlColumnPrunerOptimizer().optimize(opaque_top).as_select_node
    assert pruned_opaque is not None
    pruned_opaque_stmt = pruned_opaque.cte_sources[0].select_statement.as_select_node
    assert pruned_opaque_stmt is not None
    assert tuple(c.column_alias for c in pruned_opaque_stmt.select_columns) == ("col_a", "col_b")


def test_idempotency_and_opt_in_registration(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
) -> None:
    """Running `CommonSubgraphDeduplicationOptimizer` twice is idempotent and opt-in registration is respected."""
    assert DataflowPlanOptimization.COMMON_SUBGRAPH_DEDUPLICATION in DataflowPlanOptimization.all_optimizations()
    assert (
        DataflowPlanOptimization.COMMON_SUBGRAPH_DEDUPLICATION not in DataflowPlanOptimization.enabled_optimizations()
    )

    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    query_spec = fixture.query_parser.parse_and_validate_query(
        metric_names=("bookings_growth_2_weeks",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
    ).query_spec

    base_plan = fixture.dataflow_plan_builder.build_plan(
        query_spec=query_spec,
        optimizations=frozenset((DataflowPlanOptimization.SOURCE_SCAN,)),
    )
    optimizer = CommonSubgraphDeduplicationOptimizer()
    once = optimizer.optimize(base_plan)
    twice = optimizer.optimize(once)

    assert twice.node_count == once.node_count
    assert twice.sink_node is once.sink_node
