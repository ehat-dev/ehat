from __future__ import annotations

import logging
from typing import Mapping, Optional, Sequence

import pytest

from metricflow.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from metricflow.engine.metricflow_engine import MetricFlowQueryRequest
from metricflow.protocols.sql_client import SqlClient, SqlEngine
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow.sql.sql_plan import SqlPlanNode
from metricflow_semantic_interfaces.naming.keywords import METRIC_TIME_ELEMENT_NAME
from metricflow_semantic_interfaces.test_utils import as_datetime
from tests_metricflow.dataflow.optimizer.common_subgraph.test_common_subgraph_deduplication_optimizer import _collect
from tests_metricflow.fixtures.manifest_fixtures import MetricFlowEngineTestFixture, SemanticManifestSetup
from tests_metricflow.sql.compare_data_table import assert_data_tables_equal

logger = logging.getLogger(__name__)


def _has_nested_cte_sources(node: SqlPlanNode) -> bool:
    """Return True if any descendant SELECT inside a CTE body defines its own `cte_sources`."""
    select_node = node.as_select_node
    if select_node is not None and len(select_node.cte_sources) > 0:
        return True
    return any(_has_nested_cte_sources(parent) for parent in node.parent_nodes)


def _assert_no_nested_ctes(sql_plan_root: SqlPlanNode) -> None:
    """Assert that no top-level CTE body embeds nested `cte_sources`."""
    select_node = sql_plan_root.as_select_node
    if select_node is None:
        return
    for cte_source in select_node.cte_sources:
        assert not _has_nested_cte_sources(
            cte_source.select_statement
        ), f"Nested CTE found inside top-level CTE `{cte_source.cte_alias}`"


@pytest.mark.parametrize(
    (
        "case_name",
        "metrics",
        "group_by",
        "time_start",
        "time_end",
        "expect_fewer_group_bys",
    ),
    [
        (
            "unconstrained_pop_bookings_growth_2_weeks",
            ("bookings_growth_2_weeks",),
            (METRIC_TIME_ELEMENT_NAME,),
            None,
            None,
            True,
        ),
        (
            "unconstrained_pop_multi_offset_same_metric",
            ("bookings_month_start_compared_to_1_month_prior",),
            (METRIC_TIME_ELEMENT_NAME,),
            None,
            None,
            True,
        ),
        (
            "time_constrained_pop_bookings_growth_2_weeks",
            ("bookings_growth_2_weeks",),
            (METRIC_TIME_ELEMENT_NAME,),
            "2020-01-15",
            "2020-01-31",
            False,
        ),
        (
            "custom_granularity_offset_custom_grain_no_nested_cte",
            ("bookings_alien_day_over_alien_day",),
            ("metric_time__alien_day",),
            None,
            None,
            False,
        ),
        (
            "custom_granularity_offset_base_grain_no_nested_cte",
            ("bookings_offset_alien_day", "bookings_offset_one_alien_day"),
            (METRIC_TIME_ELEMENT_NAME,),
            None,
            None,
            False,
        ),
        (
            "conversion_metric_distinct_uuids",
            ("visit_buy_conversion_rate_7days",),
            (METRIC_TIME_ELEMENT_NAME,),
            None,
            None,
            False,
        ),
        (
            "multi_metric_derived_query",
            ("bookings", "bookings_per_booker", "bookings_per_listing"),
            (METRIC_TIME_ELEMENT_NAME,),
            None,
            None,
            False,
        ),
    ],
)
def test_common_subgraph_deduplication_output_equivalence(
    caplog: pytest.LogCaptureFixture,
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
    create_source_tables: bool,
    case_name: str,
    metrics: Sequence[str],
    group_by: Sequence[str],
    time_start: Optional[str],
    time_end: Optional[str],
    expect_fewer_group_bys: bool,
) -> None:
    """Verifies identical ordered outputs, zero errors, no nested CTEs, distinct UUIDs, and GROUP BY reduction."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    base_opts = DataflowPlanOptimization.enabled_optimizations()
    opt_opts = base_opts | frozenset((DataflowPlanOptimization.COMMON_SUBGRAPH_DEDUPLICATION,))

    base_request = MetricFlowQueryRequest.create(
        metric_names=tuple(metrics),
        group_by_names=tuple(group_by),
        order_by_names=tuple(group_by),
        time_constraint_start=as_datetime(time_start) if time_start else None,
        time_constraint_end=as_datetime(time_end) if time_end else None,
        dataflow_plan_optimizations=base_opts,
    )
    opt_request = MetricFlowQueryRequest.create(
        metric_names=tuple(metrics),
        group_by_names=tuple(group_by),
        order_by_names=tuple(group_by),
        time_constraint_start=as_datetime(time_start) if time_start else None,
        time_constraint_end=as_datetime(time_end) if time_end else None,
        dataflow_plan_optimizations=opt_opts,
    )

    caplog.clear()
    with caplog.at_level(logging.ERROR):
        explain_base = fixture.metricflow_engine.explain(base_request)
        explain_opt = fixture.metricflow_engine.explain(opt_request)
        base_result = fixture.metricflow_engine.query(base_request)
        opt_result = fixture.metricflow_engine.query(opt_request)

    logged_errors = [rec.getMessage() for rec in caplog.records if rec.levelno >= logging.ERROR]
    assert not logged_errors, f"Unexpected ERROR logs for {case_name}: {logged_errors}"

    # Verify no top-level CTE body embeds nested `cte_sources` (guards Redshift/Spark compatibility).
    opt_sql_plan = fixture.dataflow_to_sql_converter.convert_to_sql_plan(
        sql_engine_type=SqlEngine.DUCKDB,
        dataflow_plan_node=explain_opt.dataflow_plan.sink_node,
        optimization_level=SqlOptimizationLevel.O5,
    ).sql_plan
    _assert_no_nested_ctes(opt_sql_plan.render_node)

    # Verify AddGeneratedUuidColumnNodes are never merged across branches.
    assert len(_collect(explain_opt.dataflow_plan.sink_node).uuid_nodes) == len(
        _collect(explain_base.dataflow_plan.sink_node).uuid_nodes
    )

    if expect_fewer_group_bys:
        before_gb = explain_base.sql_statement.sql.upper().count("GROUP BY")
        after_gb = explain_opt.sql_statement.sql.upper().count("GROUP BY")
        assert after_gb < before_gb, f"Expected fewer GROUP BY clauses for {case_name}: {before_gb} -> {after_gb}"

    assert base_result.result_df is not None
    assert opt_result.result_df is not None
    base_cols = tuple(c.column_name.lower() for c in base_result.result_df.column_descriptions)
    opt_cols = tuple(c.column_name.lower() for c in opt_result.result_df.column_descriptions)
    assert opt_cols == base_cols, f"Column order changed for {case_name}: {base_cols} -> {opt_cols}"
    assert_data_tables_equal(
        actual=opt_result.result_df,
        expected=base_result.result_df,
        compare_names_using_lowercase=True,
        sort_columns=False,
    )


@pytest.mark.duckdb_only
def test_volatile_sequence_filter_not_deduplicated_in_duckdb(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
    sql_client: SqlClient,
    create_source_tables: bool,
) -> None:
    """Regression: volatile `nextval(...)` filter retains per-branch evaluation multiplicity on DuckDB."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    base_opts = DataflowPlanOptimization.enabled_optimizations()
    opt_opts = base_opts | frozenset((DataflowPlanOptimization.COMMON_SUBGRAPH_DEDUPLICATION,))

    seq_name = "mf_test_dedup_volatile_seq"
    sql_client.execute(f"DROP SEQUENCE IF EXISTS {seq_name}")
    try:
        sql_client.execute(f"CREATE SEQUENCE {seq_name} START 1")
        base_req = MetricFlowQueryRequest.create(
            metric_names=("bookings_growth_2_weeks",),
            group_by_names=(METRIC_TIME_ELEMENT_NAME,),
            order_by_names=(METRIC_TIME_ELEMENT_NAME,),
            where_constraints=(f"nextval('{seq_name}') <= 1000",),
            dataflow_plan_optimizations=base_opts,
        )
        base_res = fixture.metricflow_engine.query(base_req)
        base_seq_val = sql_client.query(f"SELECT nextval('{seq_name}') AS v").rows[0][0]

        sql_client.execute(f"DROP SEQUENCE IF EXISTS {seq_name}")
        sql_client.execute(f"CREATE SEQUENCE {seq_name} START 1")
        opt_req = MetricFlowQueryRequest.create(
            metric_names=("bookings_growth_2_weeks",),
            group_by_names=(METRIC_TIME_ELEMENT_NAME,),
            order_by_names=(METRIC_TIME_ELEMENT_NAME,),
            where_constraints=(f"nextval('{seq_name}') <= 1000",),
            dataflow_plan_optimizations=opt_opts,
        )
        opt_res = fixture.metricflow_engine.query(opt_req)
        opt_seq_val = sql_client.query(f"SELECT nextval('{seq_name}') AS v").rows[0][0]

        assert base_seq_val is not None and int(str(base_seq_val)) > 1
        assert base_seq_val == opt_seq_val
        assert base_res.result_df is not None and opt_res.result_df is not None
        assert_data_tables_equal(
            actual=opt_res.result_df,
            expected=base_res.result_df,
            compare_names_using_lowercase=True,
        )
    finally:
        sql_client.execute(f"DROP SEQUENCE IF EXISTS {seq_name}")


@pytest.mark.duckdb_only
def test_volatile_mod_macro_filter_not_deduplicated_in_duckdb(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
    sql_client: SqlClient,
    create_source_tables: bool,
) -> None:
    """Regression: DuckDB user macro `mod(a, b)` calling `nextval` is not normalized to a shareable operator."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    base_opts = DataflowPlanOptimization.enabled_optimizations()
    opt_opts = base_opts | frozenset((DataflowPlanOptimization.COMMON_SUBGRAPH_DEDUPLICATION,))

    seq_name = "mf_test_dedup_mod_macro_seq"
    sql_client.execute(f"DROP SEQUENCE IF EXISTS {seq_name}")
    try:
        sql_client.execute(f"CREATE SEQUENCE {seq_name} START 1")
        sql_client.execute(f"CREATE OR REPLACE MACRO main.mod(a, b) AS nextval('{seq_name}')")
        base_req = MetricFlowQueryRequest.create(
            metric_names=("bookings_growth_2_weeks",),
            group_by_names=(METRIC_TIME_ELEMENT_NAME,),
            order_by_names=(METRIC_TIME_ELEMENT_NAME,),
            where_constraints=("mod(1, 2) <= 1000",),
            dataflow_plan_optimizations=base_opts,
        )
        base_explain = fixture.metricflow_engine.explain(base_req)
        base_res = fixture.metricflow_engine.query(base_req)
        base_seq_val = sql_client.query(f"SELECT nextval('{seq_name}') AS v").rows[0][0]

        sql_client.execute(f"DROP SEQUENCE IF EXISTS {seq_name}")
        sql_client.execute(f"CREATE SEQUENCE {seq_name} START 1")
        opt_req = MetricFlowQueryRequest.create(
            metric_names=("bookings_growth_2_weeks",),
            group_by_names=(METRIC_TIME_ELEMENT_NAME,),
            order_by_names=(METRIC_TIME_ELEMENT_NAME,),
            where_constraints=("mod(1, 2) <= 1000",),
            dataflow_plan_optimizations=opt_opts,
        )
        opt_explain = fixture.metricflow_engine.explain(opt_req)
        opt_res = fixture.metricflow_engine.query(opt_req)
        opt_seq_val = sql_client.query(f"SELECT nextval('{seq_name}') AS v").rows[0][0]

        assert opt_explain.sql_statement.sql.count("mod(1, 2)") == base_explain.sql_statement.sql.count("mod(1, 2)")
        assert base_seq_val is not None and int(str(base_seq_val)) > 1
        assert base_seq_val == opt_seq_val
        assert base_res.result_df is not None and opt_res.result_df is not None
        assert_data_tables_equal(
            actual=opt_res.result_df,
            expected=base_res.result_df,
            compare_names_using_lowercase=True,
        )
    finally:
        sql_client.execute("DROP MACRO IF EXISTS main.mod")
        sql_client.execute(f"DROP SEQUENCE IF EXISTS {seq_name}")


@pytest.mark.duckdb_only
def test_mixed_consumer_global_aggregate_cte_preserves_cardinality_in_duckdb(
    sql_client: SqlClient,
) -> None:
    """Regression: O5 column pruning on a mixed-consumer ungrouped aggregate CTE keeps 1 row (not N^2 rows)."""
    from metricflow_semantics.sql.sql_exprs import (
        SqlAggregateFunctionExpression,
        SqlColumnReference,
        SqlColumnReferenceExpression,
        SqlFunction,
        SqlIntegerExpression,
    )
    from metricflow_semantics.sql.sql_join_type import SqlJoinType
    from metricflow_semantics.sql.sql_table import SqlTable

    from metricflow.sql.optimizer.optimization_levels import SqlGenerationOptionSet
    from metricflow.sql.render.duckdb_renderer import DuckDbSqlPlanRenderer
    from metricflow.sql.sql_cte_node import SqlCteNode
    from metricflow.sql.sql_plan import SqlPlan, SqlSelectColumn
    from metricflow.sql.sql_select_node import SqlJoinDescription, SqlSelectStatementNode
    from metricflow.sql.sql_table_node import SqlTableNode

    table_name = "mf_test_mixed_agg_cte_base"
    sql_client.execute(f"DROP TABLE IF EXISTS {table_name}")
    try:
        sql_client.execute(f"CREATE TABLE {table_name} (b INTEGER)")
        sql_client.execute(f"INSERT INTO {table_name} VALUES (10), (20), (30)")

        shared_cte = SqlCteNode.create(
            select_statement=SqlSelectStatementNode.create(
                description="shared_cte",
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
                from_source=SqlTableNode.create(SqlTable(schema_name=None, table_name=table_name)),
                from_source_alias="s",
            ),
            cte_alias="shared_cte",
        )
        b1 = SqlSelectStatementNode.create(
            description="b1",
            select_columns=(SqlSelectColumn(expr=SqlIntegerExpression.create(1), column_alias="one"),),
            from_source=SqlTableNode.create(SqlTable(schema_name=None, table_name="shared_cte")),
            from_source_alias="g1",
        )
        b2 = SqlSelectStatementNode.create(
            description="b2",
            select_columns=(
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(SqlColumnReference("g2", "marker")),
                    column_alias="marker",
                ),
            ),
            from_source=SqlTableNode.create(SqlTable(schema_name=None, table_name="shared_cte")),
            from_source_alias="g2",
        )
        top = SqlSelectStatementNode.create(
            description="top",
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
            from_source=b1,
            from_source_alias="b1",
            join_descs=(
                SqlJoinDescription(
                    right_source=b2,
                    right_source_alias="b2",
                    on_condition=None,
                    join_type=SqlJoinType.CROSS_JOIN,
                ),
            ),
            cte_sources=(shared_cte,),
        )

        renderer = DuckDbSqlPlanRenderer()
        unoptimized_sql = renderer.render_sql_plan(SqlPlan(render_node=top)).sql
        option_set = SqlGenerationOptionSet.options_for_level(
            level=SqlOptimizationLevel.O5,
            use_column_alias_in_group_by=False,
        )
        optimized_node: SqlPlanNode = top
        for optimizer in option_set.optimizers:
            optimized_node = optimizer.optimize(optimized_node)
        optimized_sql = renderer.render_sql_plan(SqlPlan(render_node=optimized_node)).sql

        unopt_df = sql_client.query(unoptimized_sql)
        opt_df = sql_client.query(optimized_sql)
        assert len(unopt_df.rows) == 1
        assert len(opt_df.rows) == 1
        assert_data_tables_equal(actual=opt_df, expected=unopt_df, compare_names_using_lowercase=True)
    finally:
        sql_client.execute(f"DROP TABLE IF EXISTS {table_name}")
