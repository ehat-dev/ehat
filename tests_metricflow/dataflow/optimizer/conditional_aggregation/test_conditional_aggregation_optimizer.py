from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import List, Set

import pytest
from metricflow_semantics.dag.id_prefix import StaticIdPrefix
from metricflow_semantics.dag.mf_dag import DagId
from metricflow_semantics.semantic_graph.attribute_resolution.group_by_item_set import GroupByItemSet
from metricflow_semantics.specs.dimension_spec import DimensionSpec
from metricflow_semantics.specs.entity_spec import EntitySpec
from metricflow_semantics.specs.metric_spec import MetricSpec
from metricflow_semantics.specs.simple_metric_input_spec import SimpleMetricInputSpec
from metricflow_semantics.specs.spec_set import InstanceSpecSet
from metricflow_semantics.specs.where_filter.where_filter_spec import WhereFilterSpec
from metricflow_semantics.sql.sql_bind_parameters import SqlBindParameterSet
from metricflow_semantics.sql.sql_exprs import (
    SqlCaseExpression,
    SqlLogicalExpression,
    SqlLogicalOperator,
    SqlStringExpression,
)

from metricflow.dataflow.builder.aggregation_helper import NullFillValueMapping
from metricflow.dataflow.dataflow_plan import DataflowPlan, DataflowPlanNode
from metricflow.dataflow.dataflow_plan_visitor import DataflowPlanNodeVisitorWithDefaultHandler
from metricflow.dataflow.nodes.aggregate_simple_metric_inputs import AggregateSimpleMetricInputsNode
from metricflow.dataflow.nodes.combine_aggregated_outputs import CombineAggregatedOutputsNode
from metricflow.dataflow.nodes.compute_conditional_simple_metrics import ComputeConditionalSimpleMetricsNode
from metricflow.dataflow.nodes.compute_metrics import ComputeMetricsNode
from metricflow.dataflow.nodes.filter_elements import SelectorNode
from metricflow.dataflow.nodes.where_filter import WhereFilterNode
from metricflow.dataflow.optimizer.conditional_aggregation.conditional_aggregation_optimizer import (
    ConditionalAggregationOptimizer,
)
from metricflow.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from metricflow.engine.metricflow_engine import MetricFlowQueryRequest
from metricflow.plan_conversion.to_sql_plan.dataflow_to_subquery import DataflowNodeToSqlSubqueryVisitor
from metricflow.protocols.sql_client import SqlClient, SqlEngine
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow.sql.render.big_query import BigQuerySqlPlanRenderer
from metricflow.sql.render.clickhouse import ClickHouseSqlPlanRenderer
from metricflow.sql.render.duckdb_renderer import DuckDbSqlPlanRenderer
from metricflow.sql.render.expr_renderer import DefaultSqlExpressionRenderer
from metricflow_semantic_interfaces.naming.keywords import METRIC_TIME_ELEMENT_NAME
from metricflow_semantic_interfaces.references import EntityReference
from tests_metricflow.fixtures.manifest_fixtures import MetricFlowEngineTestFixture, SemanticManifestSetup

logger = logging.getLogger(__name__)


class _NodeCollector(DataflowPlanNodeVisitorWithDefaultHandler[None]):
    def __init__(self) -> None:
        self._seen: Set[DataflowPlanNode] = set()
        self.conditional_nodes: List[ComputeConditionalSimpleMetricsNode] = []
        self.combine_nodes: List[CombineAggregatedOutputsNode] = []

    def _default_handler(self, node: DataflowPlanNode) -> None:
        if node in self._seen:
            return
        self._seen.add(node)
        for parent in node.parent_nodes:
            parent.accept(self)

    def visit_compute_conditional_simple_metrics_node(self, node: ComputeConditionalSimpleMetricsNode) -> None:
        if node in self._seen:
            return
        self._seen.add(node)
        self.conditional_nodes.append(node)
        for parent in node.parent_nodes:
            parent.accept(self)

    def visit_combine_aggregated_outputs_node(self, node: CombineAggregatedOutputsNode) -> None:
        if node in self._seen:
            return
        self._seen.add(node)
        self.combine_nodes.append(node)
        for parent in node.parent_nodes:
            parent.accept(self)


def _resolve_element_set(fixture: MetricFlowEngineTestFixture, where_template: str) -> GroupByItemSet:
    ex = fixture.metricflow_engine.explain(
        MetricFlowQueryRequest.create(
            metric_names=("booking_value",),
            where_constraints=(where_template,),
        )
    )
    found: List[WhereFilterNode] = []

    class _FindWf(DataflowPlanNodeVisitorWithDefaultHandler[None]):
        def _default_handler(self, node: DataflowPlanNode) -> None:
            for p in node.parent_nodes:
                p.accept(self)

        def visit_where_constraint_node(self, node: WhereFilterNode) -> None:
            found.append(node)
            for p in node.parent_nodes:
                p.accept(self)

    ex.dataflow_plan.sink_node.accept(_FindWf())
    assert len(found) > 0
    return found[0].filter_specs[0].element_set


def _make_optimizer(fixture: MetricFlowEngineTestFixture) -> ConditionalAggregationOptimizer:
    resolver = DataflowNodeToSqlSubqueryVisitor(
        column_association_resolver=fixture.column_association_resolver,
        semantic_manifest_lookup=fixture.semantic_manifest_lookup,
    )
    return ConditionalAggregationOptimizer(resolver)


def _collect(sink: DataflowPlanNode) -> _NodeCollector:
    collector = _NodeCollector()
    sink.accept(collector)
    return collector


def test_expr_renderer_propagates_bind_parameters_in_logical_and_case() -> None:
    """Regression: `visit_logical_expr` and `visit_case_expr` merge and return all bind parameters."""
    renderer = DefaultSqlExpressionRenderer()

    p1 = SqlStringExpression.create(
        sql_expr="country = :country",
        used_columns=("country",),
        bind_parameter_set=SqlBindParameterSet.create_from_dict({"country": "US"}),
        requires_parenthesis=True,
    )
    p2 = SqlStringExpression.create(
        sql_expr="status = :status",
        used_columns=("status",),
        bind_parameter_set=SqlBindParameterSet.create_from_dict({"status": "active"}),
        requires_parenthesis=True,
    )
    logical = SqlLogicalExpression.create(operator=SqlLogicalOperator.OR, args=(p1, p2))
    logical_rendered = renderer.render_sql_expr(logical)
    assert dict(logical_rendered.bind_parameter_set.param_dict) == {"country": "US", "status": "active"}

    then_expr = SqlStringExpression.create(
        sql_expr="amount + :bonus",
        used_columns=("amount",),
        bind_parameter_set=SqlBindParameterSet.create_from_dict({"bonus": 5}),
    )
    else_expr = SqlStringExpression.create(
        sql_expr=":fallback",
        used_columns=(),
        bind_parameter_set=SqlBindParameterSet.create_from_dict({"fallback": 0}),
    )
    case_expr = SqlCaseExpression.create(when_to_then_exprs={logical: then_expr}, else_expr=else_expr)
    case_rendered = renderer.render_sql_expr(case_expr)
    assert dict(case_rendered.bind_parameter_set.param_dict) == {
        "country": "US",
        "status": "active",
        "bonus": 5,
        "fallback": 0,
    }


def test_opt_in_registration_and_ratio_metric_collapses_full_outer_join(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
) -> None:
    """`CONDITIONAL_AGGREGATION` is opt-in and collapses `instant_booking_value_ratio` into one pass."""
    assert DataflowPlanOptimization.CONDITIONAL_AGGREGATION in DataflowPlanOptimization.all_optimizations()
    assert DataflowPlanOptimization.CONDITIONAL_AGGREGATION not in DataflowPlanOptimization.enabled_optimizations()

    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    base_opts = DataflowPlanOptimization.enabled_optimizations()
    opt_opts = base_opts | frozenset((DataflowPlanOptimization.CONDITIONAL_AGGREGATION,))

    req_base = MetricFlowQueryRequest.create(
        metric_names=("instant_booking_value_ratio",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
        dataflow_plan_optimizations=base_opts,
    )
    req_opt = MetricFlowQueryRequest.create(
        metric_names=("instant_booking_value_ratio",),
        group_by_names=(METRIC_TIME_ELEMENT_NAME,),
        dataflow_plan_optimizations=opt_opts,
    )

    ex_base = fixture.metricflow_engine.explain(req_base)
    ex_opt = fixture.metricflow_engine.explain(req_opt)

    assert "FULL OUTER JOIN" in ex_base.sql_statement.sql.upper()
    assert "FULL OUTER JOIN" not in ex_opt.sql_statement.sql.upper()
    assert "CASE" in ex_opt.sql_statement.sql.upper()
    # Unfiltered denominator present -> no outer WHERE on the conditional aggregation.
    assert "WHERE" not in ex_opt.sql_statement.sql.upper()

    collected = _collect(ex_opt.dataflow_plan.sink_node)
    assert len(collected.conditional_nodes) == 1
    assert len(collected.combine_nodes) == 0


def test_two_differently_filtered_metrics_emit_union_where_and_idempotency(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
) -> None:
    """Two filtered metrics emit `WHERE (f1) OR (f2)` and `CASE WHEN`, with zero `FULL OUTER JOIN`."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    base_opts = DataflowPlanOptimization.enabled_optimizations()
    opt_opts = base_opts | frozenset((DataflowPlanOptimization.CONDITIONAL_AGGREGATION,))

    ex_base = fixture.metricflow_engine.explain(
        MetricFlowQueryRequest.create(
            metric_names=("instant_booking_value", "booking_value_for_non_null_listing_id"),
            group_by_names=(METRIC_TIME_ELEMENT_NAME,),
            dataflow_plan_optimizations=base_opts,
        )
    )
    ex_opt = fixture.metricflow_engine.explain(
        MetricFlowQueryRequest.create(
            metric_names=("instant_booking_value", "booking_value_for_non_null_listing_id"),
            group_by_names=(METRIC_TIME_ELEMENT_NAME,),
            dataflow_plan_optimizations=opt_opts,
        )
    )

    sql_opt = ex_opt.sql_statement.sql.upper()
    assert "FULL OUTER JOIN" in ex_base.sql_statement.sql.upper()
    assert "FULL OUTER JOIN" not in sql_opt
    assert "WHERE" in sql_opt and " OR " in sql_opt
    assert sql_opt.count("GROUP BY") == 1

    # Running ConditionalAggregationOptimizer a second time is idempotent.
    second_pass = _make_optimizer(fixture).optimize(ex_opt.dataflow_plan)
    assert len(_collect(second_pass.sink_node).conditional_nodes) == 1
    assert second_pass.sink_node.functionally_identical(ex_opt.dataflow_plan.sink_node)


def test_scalar_totals_replaces_cross_join(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
    sql_client: SqlClient,
) -> None:
    """Empty group-by scalar totals collapse `CROSS JOIN` into one ungrouped conditional aggregation."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    base_opts = DataflowPlanOptimization.enabled_optimizations()
    opt_opts = base_opts | frozenset((DataflowPlanOptimization.CONDITIONAL_AGGREGATION,))

    ex_base = fixture.metricflow_engine.explain(
        MetricFlowQueryRequest.create(
            metric_names=("instant_booking_value", "booking_value"),
            group_by_names=(),
            dataflow_plan_optimizations=base_opts,
        )
    )
    ex_opt = fixture.metricflow_engine.explain(
        MetricFlowQueryRequest.create(
            metric_names=("instant_booking_value", "booking_value"),
            group_by_names=(),
            dataflow_plan_optimizations=opt_opts,
        )
    )

    assert "CROSS JOIN" in ex_base.sql_statement.sql.upper()
    if sql_client.sql_engine_type is SqlEngine.CLICKHOUSE:
        # ClickHouse retains filtered scalar CROSS JOIN subqueries to preserve non-nullable `0` empty semantics.
        assert "CROSS JOIN" in ex_opt.sql_statement.sql.upper()
        assert "CASE" not in ex_opt.sql_statement.sql.upper()
    else:
        assert "CROSS JOIN" not in ex_opt.sql_statement.sql.upper()
    assert "GROUP BY" not in ex_opt.sql_statement.sql.upper()
    assert len(_collect(ex_opt.dataflow_plan.sink_node).conditional_nodes) == 1


def test_partial_merge_with_count_distinct_metric(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
) -> None:
    """`COUNT_DISTINCT` (`bookers`) stays separate while compatible simple metrics merge under `CombineAggregatedOutputsNode`."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    opt_opts = DataflowPlanOptimization.enabled_optimizations() | frozenset(
        (DataflowPlanOptimization.CONDITIONAL_AGGREGATION,)
    )

    ex_opt = fixture.metricflow_engine.explain(
        MetricFlowQueryRequest.create(
            metric_names=("instant_booking_value", "booking_value_for_non_null_listing_id", "bookers"),
            group_by_names=(METRIC_TIME_ELEMENT_NAME,),
            dataflow_plan_optimizations=opt_opts,
        )
    )
    collected = _collect(ex_opt.dataflow_plan.sink_node)
    # `instant_booking_value` + `booking_value_for_non_null_listing_id` merge into one conditional node; `bookers` stays separate.
    assert len(collected.conditional_nodes) == 1
    assert len(collected.combine_nodes) == 1
    assert len(collected.combine_nodes[0].parent_nodes) == 2


def test_shared_dimension_join_merges_structurally_without_pr2(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
) -> None:
    """Branches with separate but structurally identical `JoinOnEntitiesNode`s merge cleanly standalone."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    opt_opts = DataflowPlanOptimization.enabled_optimizations() | frozenset(
        (DataflowPlanOptimization.CONDITIONAL_AGGREGATION,)
    )

    ex_opt = fixture.metricflow_engine.explain(
        MetricFlowQueryRequest.create(
            metric_names=("instant_booking_value", "booking_value"),
            group_by_names=("listing__country_latest",),
            dataflow_plan_optimizations=opt_opts,
        )
    )
    collected = _collect(ex_opt.dataflow_plan.sink_node)
    assert len(collected.conditional_nodes) == 1
    assert "FULL OUTER JOIN" not in ex_opt.sql_statement.sql.upper()


def test_clickhouse_and_bigquery_rendering_and_shadowing_guard(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Conditional aggregation renders cleanly on ClickHouse and BigQuery, and guards ClickHouse alias shadowing."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    opt_opts = DataflowPlanOptimization.enabled_optimizations() | frozenset(
        (DataflowPlanOptimization.CONDITIONAL_AGGREGATION,)
    )

    ex_opt = fixture.metricflow_engine.explain(
        MetricFlowQueryRequest.create(
            metric_names=("instant_booking_value", "booking_value_for_non_null_listing_id"),
            group_by_names=(METRIC_TIME_ELEMENT_NAME,),
            dataflow_plan_optimizations=opt_opts,
        )
    )

    caplog.clear()
    with caplog.at_level(logging.ERROR):
        ch_plan = fixture.dataflow_to_sql_converter.convert_to_sql_plan(
            sql_engine_type=SqlEngine.CLICKHOUSE,
            dataflow_plan_node=ex_opt.dataflow_plan.sink_node,
            optimization_level=SqlOptimizationLevel.O5,
        ).sql_plan
        ch_sql = ClickHouseSqlPlanRenderer().render_sql_plan(ch_plan).sql

        bq_plan = fixture.dataflow_to_sql_converter.convert_to_sql_plan(
            sql_engine_type=SqlEngine.BIGQUERY,
            dataflow_plan_node=ex_opt.dataflow_plan.sink_node,
            optimization_level=SqlOptimizationLevel.O5,
        ).sql_plan
        bq_sql = BigQuerySqlPlanRenderer().render_sql_plan(bq_plan).sql

    assert not [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert "FULL OUTER JOIN" not in ch_sql.upper()
    assert "CASE" in ch_sql.upper()
    assert "FULL OUTER JOIN" not in bq_sql.upper()
    assert "GROUP BY" in bq_sql.upper()

    # ClickHouse reused measure input (`instant_booking_value_ratio`): retains `__booking_value` so the
    # denominator alias `AS booking_value` never shadows the measure column inside the sibling aggregate.
    ex_ratio = fixture.metricflow_engine.explain(
        MetricFlowQueryRequest.create(
            metric_names=("instant_booking_value_ratio",),
            group_by_names=(METRIC_TIME_ELEMENT_NAME,),
            dataflow_plan_optimizations=opt_opts,
        )
    )
    ch_ratio_plan = fixture.dataflow_to_sql_converter.convert_to_sql_plan(
        sql_engine_type=SqlEngine.CLICKHOUSE,
        dataflow_plan_node=ex_ratio.dataflow_plan.sink_node,
        optimization_level=SqlOptimizationLevel.O5,
    ).sql_plan
    ch_ratio_sql = ClickHouseSqlPlanRenderer().render_sql_plan(ch_ratio_plan).sql
    assert "FULL OUTER JOIN" not in ch_ratio_sql.upper()
    assert "__booking_value" in ch_ratio_sql

    # ClickHouse scalar totals (`group_by=()`): avoids `CASE WHEN` Nullable promotion via `CROSS JOIN` fallback
    # so empty non-nullable aggregates preserve ClickHouse's `0` empty-input semantics.
    ex_scalar = fixture.metricflow_engine.explain(
        MetricFlowQueryRequest.create(
            metric_names=("instant_booking_value", "booking_value"),
            group_by_names=(),
            dataflow_plan_optimizations=opt_opts,
        )
    )
    ch_scalar_plan = fixture.dataflow_to_sql_converter.convert_to_sql_plan(
        sql_engine_type=SqlEngine.CLICKHOUSE,
        dataflow_plan_node=ex_scalar.dataflow_plan.sink_node,
        optimization_level=SqlOptimizationLevel.O5,
    ).sql_plan
    ch_scalar_sql = ClickHouseSqlPlanRenderer().render_sql_plan(ch_scalar_plan).sql
    assert "CROSS JOIN" in ch_scalar_sql.upper()
    assert "CASE" not in ch_scalar_sql.upper()

    # ClickHouse shadowing guard: if an output metric alias collides with a filter column (`booking__is_instant`),
    # the optimizer must refuse to merge!
    source = fixture.read_node_mapping["bookings_source"]
    is_instant_spec = DimensionSpec(element_name="is_instant", entity_links=(EntityReference("booking"),))
    listing_entity_spec = EntitySpec(element_name="listing", entity_links=())
    smi_spec = SimpleMetricInputSpec(element_name="booking_value")
    filter_is_instant = WhereFilterSpec(
        where_sql="booking__is_instant = true",
        bind_parameters=SqlBindParameterSet(),
        element_set=_resolve_element_set(fixture, "{{ Dimension('booking__is_instant') }} = true"),
    )

    def _make_branch(metric_alias: str, filters: tuple[WhereFilterSpec, ...]) -> DataflowPlanNode:
        sel_pre = SelectorNode.create(
            parent_node=source,
            include_specs=InstanceSpecSet(
                simple_metric_input_specs=(smi_spec,),
                dimension_specs=(is_instant_spec,),
                entity_specs=(listing_entity_spec,),
            ),
        )
        filtered: DataflowPlanNode = (
            WhereFilterNode.create(parent_node=sel_pre, filter_specs=filters, always_apply=False)
            if filters
            else sel_pre
        )
        sel_agg = SelectorNode.create(
            parent_node=filtered,
            include_specs=InstanceSpecSet(
                simple_metric_input_specs=(smi_spec,),
                entity_specs=(listing_entity_spec,),
            ),
        )
        agg = AggregateSimpleMetricInputsNode.create(
            parent_node=sel_agg,
            null_fill_value_mapping=NullFillValueMapping.create({"booking_value": None}),
        )
        return ComputeMetricsNode.create(
            parent_node=agg,
            computed_metric_specs=(MetricSpec.create(element_name="booking_value", alias=metric_alias),),
            passthrough_metric_specs=(),
            aggregated_to_elements={listing_entity_spec},
        )

    b_shadow = _make_branch("booking__is_instant", (filter_is_instant,))
    b_normal = _make_branch("total_booking_value", ())
    plan_shadow = DataflowPlan(
        plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
        sink_nodes=[CombineAggregatedOutputsNode.create(parent_nodes=(b_shadow, b_normal))],
    )
    opt_shadow = _make_optimizer(fixture).optimize(plan_shadow)
    assert len(_collect(opt_shadow.sink_node).conditional_nodes) == 0


def test_bind_parameter_propagation_conflict_and_unsafe_filter_guards(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
) -> None:
    """Parameterized filters propagate bind params; conflicts, volatile/div/cast filters, and alias collisions bail out."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    source = fixture.read_node_mapping["bookings_source"]
    is_instant_spec = DimensionSpec(element_name="is_instant", entity_links=(EntityReference("booking"),))
    listing_entity_spec = EntitySpec(element_name="listing", entity_links=())
    smi_spec = SimpleMetricInputSpec(element_name="booking_value")

    def _make_branch(metric_alias: str, filters: tuple[WhereFilterSpec, ...]) -> DataflowPlanNode:
        sel_pre = SelectorNode.create(
            parent_node=source,
            include_specs=InstanceSpecSet(
                simple_metric_input_specs=(smi_spec,),
                dimension_specs=(is_instant_spec,),
                entity_specs=(listing_entity_spec,),
            ),
        )
        filtered: DataflowPlanNode = (
            WhereFilterNode.create(parent_node=sel_pre, filter_specs=filters, always_apply=False)
            if filters
            else sel_pre
        )
        sel_agg = SelectorNode.create(
            parent_node=filtered,
            include_specs=InstanceSpecSet(
                simple_metric_input_specs=(smi_spec,),
                entity_specs=(listing_entity_spec,),
            ),
        )
        agg = AggregateSimpleMetricInputsNode.create(
            parent_node=sel_agg,
            null_fill_value_mapping=NullFillValueMapping.create({"booking_value": None}),
        )
        return ComputeMetricsNode.create(
            parent_node=agg,
            computed_metric_specs=(MetricSpec.create(element_name="booking_value", alias=metric_alias),),
            passthrough_metric_specs=(),
            aggregated_to_elements={listing_entity_spec},
        )

    # 1. Compatible distinct bind parameters merge and propagate through CASE WHEN and WHERE OR!
    is_instant_element_set = _resolve_element_set(fixture, "{{ Dimension('booking__is_instant') }} = true")
    listing_element_set = _resolve_element_set(fixture, "{{ Entity('listing') }} IS NOT NULL")
    f_p1 = WhereFilterSpec(
        where_sql="booking__is_instant = :flag_a",
        bind_parameters=SqlBindParameterSet.create_from_dict({"flag_a": True}),
        element_set=is_instant_element_set,
    )
    f_p2 = WhereFilterSpec(
        where_sql="booking__is_instant = :flag_b",
        bind_parameters=SqlBindParameterSet.create_from_dict({"flag_b": False}),
        element_set=is_instant_element_set,
    )
    plan_params = DataflowPlan(
        plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
        sink_nodes=[
            CombineAggregatedOutputsNode.create(
                parent_nodes=(_make_branch("m_true", (f_p1,)), _make_branch("m_false", (f_p2,)))
            )
        ],
    )
    opt_params = _make_optimizer(fixture).optimize(plan_params)
    assert len(_collect(opt_params.sink_node).conditional_nodes) == 1
    sql_plan = fixture.dataflow_to_sql_converter.convert_to_sql_plan(
        sql_engine_type=SqlEngine.DUCKDB,
        dataflow_plan_node=opt_params.sink_node,
        optimization_level=SqlOptimizationLevel.O5,
    ).sql_plan
    rendered = DuckDbSqlPlanRenderer().render_sql_plan(sql_plan)
    assert dict(rendered.bind_parameter_set.param_dict) == {"flag_a": True, "flag_b": False}

    # 1b. Filtered (parameterized) + unfiltered pair has NO outer WHERE, proving `CASE WHEN` itself propagates `:flag_a`.
    plan_case_only_param = DataflowPlan(
        plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
        sink_nodes=[
            CombineAggregatedOutputsNode.create(
                parent_nodes=(_make_branch("m_true", (f_p1,)), _make_branch("m_all", ()))
            )
        ],
    )
    opt_case_only = _make_optimizer(fixture).optimize(plan_case_only_param)
    assert len(_collect(opt_case_only.sink_node).conditional_nodes) == 1
    case_only_sql_plan = fixture.dataflow_to_sql_converter.convert_to_sql_plan(
        sql_engine_type=SqlEngine.DUCKDB,
        dataflow_plan_node=opt_case_only.sink_node,
        optimization_level=SqlOptimizationLevel.O5,
    ).sql_plan
    case_only_rendered = DuckDbSqlPlanRenderer().render_sql_plan(case_only_sql_plan)
    assert "WHERE" not in case_only_rendered.sql.upper()
    assert dict(case_only_rendered.bind_parameter_set.param_dict) == {"flag_a": True}

    # 2. Conflicting bind parameter values (including typed `True` vs `1`) -> refuse to merge!
    f_conflict = WhereFilterSpec(
        where_sql="booking__is_instant = :flag_a",
        bind_parameters=SqlBindParameterSet.create_from_dict({"flag_a": False}),
        element_set=is_instant_element_set,
    )
    f_typed_conflict = WhereFilterSpec(
        where_sql="booking__is_instant = :flag_a",
        bind_parameters=SqlBindParameterSet.create_from_dict({"flag_a": 1}),
        element_set=is_instant_element_set,
    )
    for conflicting_filter in (f_conflict, f_typed_conflict):
        plan_conflict = DataflowPlan(
            plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
            sink_nodes=[
                CombineAggregatedOutputsNode.create(
                    parent_nodes=(_make_branch("m_true", (f_p1,)), _make_branch("m_conflict", (conflicting_filter,)))
                )
            ],
        )
        opt_conflict = _make_optimizer(fixture).optimize(plan_conflict)
        assert len(_collect(opt_conflict.sink_node).conditional_nodes) == 0

    # 3. Output metric column alias collision -> refuse to merge!
    plan_dup_alias = DataflowPlan(
        plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
        sink_nodes=[
            CombineAggregatedOutputsNode.create(
                parent_nodes=(_make_branch("same_alias", (f_p1,)), _make_branch("same_alias", (f_p2,)))
            )
        ],
    )
    opt_dup = _make_optimizer(fixture).optimize(plan_dup_alias)
    assert len(_collect(opt_dup.sink_node).conditional_nodes) == 0

    # 4. Unsafe filters (volatile, division, non-literal cast, quoted macro, undeclared raw column, comments,
    #    multiline literals) -> refuse to merge! Every filter below uses only declared `booking__is_instant`
    #    (except the explicit measure-reference check) so each guard is directly exercised.
    for unsafe_sql in (
        "random() < 0.5",
        "nextval('s') <= 10",
        "mod(1, 2) <= 10",
        '"date_to_date_str"(1) = 1',
        "1 / booking__is_instant > 0",
        "CAST(booking__is_instant AS INT) = 1",
        "CAST(('now') AS TIMESTAMP) > booking__is_instant",
        "booking_value > 10",
        "booking__is_instant -- trailing comment",
        "booking__is_instant /* block comment */",
        "booking__is_instant = true AND 'a\n%' = 'a\n%'",
    ):
        f_unsafe = WhereFilterSpec(
            where_sql=unsafe_sql,
            bind_parameters=SqlBindParameterSet(),
            element_set=is_instant_element_set,
        )
        plan_unsafe = DataflowPlan(
            plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
            sink_nodes=[
                CombineAggregatedOutputsNode.create(
                    parent_nodes=(_make_branch("m_unsafe", (f_unsafe,)), _make_branch("m_total", ()))
                )
            ],
        )
        opt_unsafe = _make_optimizer(fixture).optimize(plan_unsafe)
        assert len(_collect(opt_unsafe.sink_node).conditional_nodes) == 0, unsafe_sql

    # 5. Five segmented branches collapse into one ComputeConditionalSimpleMetricsNode!
    five_branches = tuple(
        _make_branch(
            f"seg_{i}",
            (
                WhereFilterSpec(
                    where_sql=f"listing = {i}",
                    bind_parameters=SqlBindParameterSet(),
                    element_set=listing_element_set,
                ),
            ),
        )
        for i in range(5)
    )
    plan_five = DataflowPlan(
        plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
        sink_nodes=[CombineAggregatedOutputsNode.create(parent_nodes=five_branches)],
    )
    opt_five = _make_optimizer(fixture).optimize(plan_five)
    collected_five = _collect(opt_five.sink_node)
    assert len(collected_five.conditional_nodes) == 1
    assert len(collected_five.conditional_nodes[0].conditional_metric_specs) == 5
    assert len(collected_five.combine_nodes) == 0


def test_negative_fallbacks_semi_additive_and_percentile(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
) -> None:
    """Semi-additive ratio (`regional_starting_balance_ratios`) and percentile metrics fall back safely."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    opt_opts = DataflowPlanOptimization.enabled_optimizations() | frozenset(
        (DataflowPlanOptimization.CONDITIONAL_AGGREGATION,)
    )

    ex_semi = fixture.metricflow_engine.explain(
        MetricFlowQueryRequest.create(
            metric_names=("regional_starting_balance_ratios",),
            group_by_names=(METRIC_TIME_ELEMENT_NAME,),
            dataflow_plan_optimizations=opt_opts,
        )
    )
    assert len(_collect(ex_semi.dataflow_plan.sink_node).conditional_nodes) == 0

    ex_p99 = fixture.metricflow_engine.explain(
        MetricFlowQueryRequest.create(
            metric_names=("booking_value_p99", "instant_booking_value"),
            group_by_names=(METRIC_TIME_ELEMENT_NAME,),
            dataflow_plan_optimizations=opt_opts,
        )
    )
    assert len(_collect(ex_p99.dataflow_plan.sink_node).conditional_nodes) == 0


def test_unsafe_source_expressions_order_by_limit_and_diamond_dag_scaling(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
) -> None:
    """Regressions: unsafe/volatile source SQL, `OrderByLimitNode` base, and 20-layer diamond DAG scaling."""
    from metricflow_semantics.sql.sql_exprs import SqlStringExpression
    from metricflow_semantics.sql.sql_table import SqlTable

    from metricflow.dataflow.nodes.order_by_limit import OrderByLimitNode
    from metricflow.dataflow.nodes.read_sql_source import ReadSqlSourceNode
    from metricflow.dataset.sql_dataset import SqlDataSet
    from metricflow.sql.sql_plan import SqlSelectColumn
    from metricflow.sql.sql_select_node import SqlSelectStatementNode
    from metricflow.sql.sql_table_node import SqlTableNode

    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    source = fixture.read_node_mapping["bookings_source"]
    is_instant_spec = DimensionSpec(element_name="is_instant", entity_links=(EntityReference("booking"),))
    listing_entity_spec = EntitySpec(element_name="listing", entity_links=())
    smi_spec = SimpleMetricInputSpec(element_name="booking_value")
    is_instant_element_set = _resolve_element_set(fixture, "{{ Dimension('booking__is_instant') }} = true")
    f_instant = WhereFilterSpec(
        where_sql="booking__is_instant = true",
        bind_parameters=SqlBindParameterSet(),
        element_set=is_instant_element_set,
    )

    def _build_pair_over_base(base_node: DataflowPlanNode) -> DataflowPlan:
        def _branch(alias: str, filters: tuple[WhereFilterSpec, ...]) -> DataflowPlanNode:
            sel_pre = SelectorNode.create(
                parent_node=base_node,
                include_specs=InstanceSpecSet(
                    simple_metric_input_specs=(smi_spec,),
                    dimension_specs=(is_instant_spec,),
                    entity_specs=(listing_entity_spec,),
                ),
            )
            filtered: DataflowPlanNode = (
                WhereFilterNode.create(parent_node=sel_pre, filter_specs=filters, always_apply=False)
                if filters
                else sel_pre
            )
            sel_agg = SelectorNode.create(
                parent_node=filtered,
                include_specs=InstanceSpecSet(
                    simple_metric_input_specs=(smi_spec,),
                    entity_specs=(listing_entity_spec,),
                ),
            )
            agg = AggregateSimpleMetricInputsNode.create(
                parent_node=sel_agg,
                null_fill_value_mapping=NullFillValueMapping.create({"booking_value": None}),
            )
            return ComputeMetricsNode.create(
                parent_node=agg,
                computed_metric_specs=(MetricSpec.create(element_name="booking_value", alias=alias),),
                passthrough_metric_specs=(),
                aggregated_to_elements={listing_entity_spec},
            )

        return DataflowPlan(
            plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
            sink_nodes=[
                CombineAggregatedOutputsNode.create(
                    parent_nodes=(_branch("m_filtered", (f_instant,)), _branch("m_all", ()))
                )
            ],
        )

    # 1. `OrderByLimitNode` inside base must not be merged (potentially non-deterministic row selection).
    limited_base = OrderByLimitNode.create(order_by_specs=(), parent_node=source, limit=10)
    opt_limited = _make_optimizer(fixture).optimize(_build_pair_over_base(limited_base))
    assert len(_collect(opt_limited.sink_node).conditional_nodes) == 0

    # 2. Unsafe measure expressions (`CAST(booking_value AS INTEGER)`, multiline `LIKE`, overflowing `booking_value * 100`,
    #    non-literal unary `-booking_value`) and volatile dimension (`nextval('s') % 2 = 1`) in a `ReadSqlSourceNode`
    #    must all be rejected by the pruned source-expression safety check.
    orig_select = source.data_set.checked_sql_select_node
    for bad_col_alias, bad_sql in (
        ("__booking_value", "CAST(booking_value AS INTEGER)"),
        ("__booking_value", "CASE WHEN is_instant AND 'a\n%' LIKE 'a\n%' THEN 1 ELSE 0 END"),
        ("__booking_value", "booking_value * 100"),
        ("__booking_value", "-booking_value"),
        ("booking__is_instant", "nextval('s') % 2 = 1"),
    ):
        mutated_cols = tuple(
            SqlSelectColumn(expr=SqlStringExpression.create(bad_sql), column_alias=col.column_alias)
            if col.column_alias == bad_col_alias
            else col
            for col in orig_select.select_columns
        )
        mutated_ds = SqlDataSet(
            instance_set=source.data_set.instance_set,
            sql_select_node=SqlSelectStatementNode.create(
                description="mutated_source",
                select_columns=mutated_cols,
                from_source=SqlTableNode.create(SqlTable(schema_name="demo", table_name="fct_bookings")),
                from_source_alias="src",
            ),
        )
        bad_source = ReadSqlSourceNode.create(mutated_ds)
        opt_bad = _make_optimizer(fixture).optimize(_build_pair_over_base(bad_source))
        assert len(_collect(opt_bad.sink_node).conditional_nodes) == 0, bad_sql

    # 3. 20-layer diamond DAG runs in linear O(V + E) time without exponential `node_count` traversal.
    cur: DataflowPlanNode = source
    for _ in range(20):
        cur = CombineAggregatedOutputsNode.create(parent_nodes=(cur, cur))
    diamond_plan = DataflowPlan(
        plan_id=DagId.from_id_prefix(StaticIdPrefix.DATAFLOW_PLAN_PREFIX),
        sink_nodes=[cur],
    )
    opt_diamond = _make_optimizer(fixture).optimize(diamond_plan)
    assert opt_diamond.sink_node is not None
