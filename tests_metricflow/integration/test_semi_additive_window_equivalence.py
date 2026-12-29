from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Tuple

import pytest
from metricflow_semantics.aggregation_properties import AggregationState
from metricflow_semantics.instances import (
    EntityInstance,
    InstanceSet,
    SimpleMetricInputInstance,
    TimeDimensionInstance,
)
from metricflow_semantics.semantic_graph.attribute_resolution.group_by_item_set import GroupByItemSet
from metricflow_semantics.specs.column_assoc import ColumnAssociation
from metricflow_semantics.specs.entity_spec import EntitySpec
from metricflow_semantics.specs.simple_metric_input_spec import SimpleMetricInputSpec
from metricflow_semantics.specs.time_dimension_spec import TimeDimensionSpec
from metricflow_semantics.specs.where_filter.where_filter_spec import WhereFilterSpec
from metricflow_semantics.sql.sql_bind_parameters import SqlBindParameterSet
from metricflow_semantics.sql.sql_exprs import (
    SqlColumnReference,
    SqlColumnReferenceExpression,
    SqlStringExpression,
)
from metricflow_semantics.sql.sql_join_type import SqlJoinType
from metricflow_semantics.sql.sql_table import SqlTable
from metricflow_semantics.time.granularity import ExpandedTimeGranularity

from metricflow.dataflow.builder.aggregation_helper import NullFillValueMapping
from metricflow.dataflow.nodes.aggregate_simple_metric_inputs import AggregateSimpleMetricInputsNode
from metricflow.dataflow.nodes.combine_aggregated_outputs import CombineAggregatedOutputsNode
from metricflow.dataflow.nodes.join_over_time import JoinOverTimeRangeNode
from metricflow.dataflow.nodes.join_to_time_spine import JoinToTimeSpineNode
from metricflow.dataflow.nodes.read_sql_source import ReadSqlSourceNode
from metricflow.dataflow.nodes.semi_additive_join import SemiAdditiveJoinNode
from metricflow.dataflow.nodes.where_filter import WhereFilterNode
from metricflow.dataset.sql_dataset import SqlDataSet
from metricflow.engine.metricflow_engine import MetricFlowQueryRequest
from metricflow.plan_conversion.to_sql_plan.dataflow_to_subquery import DataflowNodeToSqlSubqueryVisitor
from metricflow.plan_conversion.to_sql_plan.semi_additive_window_helpers import (
    can_use_window_function_for_semi_additive,
    is_deterministic_sql_expr,
    select_safe_window_column_alias,
)
from metricflow.protocols.sql_client import SqlClient, SqlEngine
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow.sql.render.athena import AthenaSqlPlanRenderer
from metricflow.sql.render.big_query import BigQuerySqlPlanRenderer
from metricflow.sql.render.clickhouse import ClickHouseSqlPlanRenderer
from metricflow.sql.render.databricks import DatabricksSqlPlanRenderer
from metricflow.sql.render.duckdb_renderer import DuckDbSqlPlanRenderer
from metricflow.sql.render.postgres import PostgresSQLSqlPlanRenderer
from metricflow.sql.render.redshift import RedshiftSqlPlanRenderer
from metricflow.sql.render.snowflake import SnowflakeSqlPlanRenderer
from metricflow.sql.render.sql_plan_renderer import SqlPlanRenderer
from metricflow.sql.render.trino import TrinoSqlPlanRenderer
from metricflow.sql.render.vertica import VerticaSqlPlanRenderer
from metricflow.sql.sql_plan import SqlSelectColumn
from metricflow.sql.sql_select_node import SqlSelectStatementNode
from metricflow.sql.sql_table_node import SqlTableNode
from metricflow_semantic_interfaces.naming.keywords import METRIC_TIME_ELEMENT_NAME
from metricflow_semantic_interfaces.references import (
    EntityReference,
    SemanticModelElementReference,
    SemanticModelReference,
)
from metricflow_semantic_interfaces.type_enums import AggregationType, DatePart, TimeGranularity
from tests_metricflow.fixtures.manifest_fixtures import MetricFlowEngineTestFixture, SemanticManifestSetup
from tests_metricflow.sql.compare_data_table import assert_data_tables_equal

logger = logging.getLogger(__name__)

_ALL_ENGINE_RENDERERS: Tuple[Tuple[SqlEngine, SqlPlanRenderer], ...] = (
    (SqlEngine.DUCKDB, DuckDbSqlPlanRenderer()),
    (SqlEngine.SNOWFLAKE, SnowflakeSqlPlanRenderer()),
    (SqlEngine.BIGQUERY, BigQuerySqlPlanRenderer()),
    (SqlEngine.POSTGRES, PostgresSQLSqlPlanRenderer()),
    (SqlEngine.CLICKHOUSE, ClickHouseSqlPlanRenderer()),
    (SqlEngine.DATABRICKS, DatabricksSqlPlanRenderer()),
    (SqlEngine.REDSHIFT, RedshiftSqlPlanRenderer()),
    (SqlEngine.TRINO, TrinoSqlPlanRenderer()),
    (SqlEngine.VERTICA, VerticaSqlPlanRenderer()),
    (SqlEngine.ATHENA, AthenaSqlPlanRenderer()),
)


@pytest.mark.parametrize(("sql_engine", "renderer"), _ALL_ENGINE_RENDERERS)
def test_semi_additive_window_renders_single_scan_across_all_dialects(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
    caplog: pytest.LogCaptureFixture,
    sql_engine: SqlEngine,
    renderer: SqlPlanRenderer,
) -> None:
    """Window rendering produces valid single-scan SQL across all 10 supported SQL dialects at O5."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]

    for metric_name, group_by_names, expect_is_not_null in (
        ("current_account_balance_by_user", ("user",), True),
        ("total_account_balance_first_day", (METRIC_TIME_ELEMENT_NAME,), False),
        ("total_account_balance_first_day_of_month", (), False),
    ):
        ex = fixture.metricflow_engine.explain(
            MetricFlowQueryRequest.create(
                metric_names=(metric_name,),
                group_by_names=group_by_names,
            )
        )
        caplog.clear()
        with caplog.at_level(logging.ERROR):
            base_plan = fixture.dataflow_to_sql_converter.convert_to_sql_plan(
                sql_engine_type=sql_engine,
                dataflow_plan_node=ex.dataflow_plan.sink_node,
                optimization_level=SqlOptimizationLevel.O5,
                use_window_function_for_semi_additive=False,
            ).sql_plan
            win_plan = fixture.dataflow_to_sql_converter.convert_to_sql_plan(
                sql_engine_type=sql_engine,
                dataflow_plan_node=ex.dataflow_plan.sink_node,
                optimization_level=SqlOptimizationLevel.O5,
                use_window_function_for_semi_additive=True,
            ).sql_plan
            base_sql = renderer.render_sql_plan(base_plan).sql
            win_sql = renderer.render_sql_plan(win_plan).sql

        assert not [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
        assert base_sql.lower().count("fct_accounts") == 2, f"Expected 2 base scans on {sql_engine}"
        # BigQuery allows FLOAT64 in GROUP BY / INNER JOIN but prohibits FLOAT64 in window PARTITION BY, so
        # entity-partitioned semi-additive queries retain the self-join fallback on BigQuery while global and
        # time-dimension-only semi-additive queries still render single-pass window SQL.
        if sql_engine is SqlEngine.BIGQUERY and expect_is_not_null:
            assert win_sql.lower().count("fct_accounts") == 2, f"Expected BigQuery entity fallback:\n{win_sql}"
            assert "OVER (" not in win_sql.upper(), f"Unexpected entity window on BigQuery:\n{win_sql}"
            continue
        assert win_sql.lower().count("fct_accounts") == 1, f"Expected 1 window scan on {sql_engine}:\n{win_sql}"
        assert "OVER (" in win_sql.upper(), f"Expected window OVER () on {sql_engine}:\n{win_sql}"
        assert "INNER JOIN" not in win_sql.upper(), f"Unexpected self-INNER JOIN on {sql_engine}:\n{win_sql}"
        if expect_is_not_null:
            assert "IS NOT NULL" in win_sql.upper(), f"Expected entity IS NOT NULL guard on {sql_engine}:\n{win_sql}"


@pytest.mark.parametrize(
    (
        "case_name",
        "metric_names",
        "group_by_names",
        "where_constraints",
        "expected_base_scans",
        "expected_win_scans",
        "has_entity_partition",
    ),
    [
        ("entity_grouped_max", ("current_account_balance_by_user",), ("user",), (), 2, 1, True),
        ("entity_partition_week_window", ("current_account_balance_by_user",), ("metric_time__week",), (), 2, 1, True),
        ("global_first_day_by_day", ("total_account_balance_first_day",), (METRIC_TIME_ELEMENT_NAME,), (), 2, 1, False),
        ("global_first_day_by_week", ("total_account_balance_first_day",), ("metric_time__week",), (), 2, 1, False),
        ("global_first_day_scalar", ("total_account_balance_first_day",), (), (), 2, 1, False),
        ("non_default_grain_month", ("total_account_balance_first_day_of_month",), (), (), 2, 1, False),
        (
            "with_local_where_filter",
            ("current_account_balance_by_user",),
            ("user",),
            ("{{ Dimension('account__account_type') }} = 'savings'",),
            2,
            1,
            True,
        ),
        (
            "with_joined_dimension_where",
            ("current_account_balance_by_user",),
            ("user",),
            ("{{ Dimension('user__home_state_latest') }} = 'CA'",),
            2,
            1,
            True,
        ),
        (
            "semi_additive_ratio_with_o5_ctes",
            ("regional_starting_balance_ratios",),
            (METRIC_TIME_ELEMENT_NAME,),
            (),
            1,
            1,
            False,
        ),
    ],
)
def test_semi_additive_window_execution_equivalence(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
    sql_client: SqlClient,
    create_source_tables: bool,
    caplog: pytest.LogCaptureFixture,
    case_name: str,
    metric_names: Tuple[str, ...],
    group_by_names: Tuple[str, ...],
    where_constraints: Tuple[str, ...],
    expected_base_scans: int,
    expected_win_scans: int,
    has_entity_partition: bool,
) -> None:
    """Execute real MetricFlow semi-additive queries (O5) and verify exact equivalence and 2x -> 1x scan reduction."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    ex = fixture.metricflow_engine.explain(
        MetricFlowQueryRequest.create(
            metric_names=metric_names,
            group_by_names=group_by_names,
            order_by_names=group_by_names,
            where_constraints=where_constraints,
        )
    )

    caplog.clear()
    with caplog.at_level(logging.ERROR):
        base_plan = fixture.dataflow_to_sql_converter.convert_to_sql_plan(
            sql_engine_type=sql_client.sql_engine_type,
            dataflow_plan_node=ex.dataflow_plan.sink_node,
            optimization_level=SqlOptimizationLevel.O5,
            use_window_function_for_semi_additive=False,
        ).sql_plan
        win_plan = fixture.dataflow_to_sql_converter.convert_to_sql_plan(
            sql_engine_type=sql_client.sql_engine_type,
            dataflow_plan_node=ex.dataflow_plan.sink_node,
            optimization_level=SqlOptimizationLevel.O5,
            use_window_function_for_semi_additive=True,
        ).sql_plan

    assert not [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    base_rendered = sql_client.sql_plan_renderer.render_sql_plan(base_plan)
    win_rendered = sql_client.sql_plan_renderer.render_sql_plan(win_plan)

    assert base_rendered.sql.lower().count("fct_accounts") == expected_base_scans, case_name
    if sql_client.sql_engine_type is SqlEngine.BIGQUERY and has_entity_partition:
        assert (
            win_rendered.sql.lower().count("fct_accounts") == expected_base_scans
        ), f"Expected BigQuery entity-partition fallback for {case_name}:\n{win_rendered.sql}"
        assert (
            "OVER (" not in win_rendered.sql.upper()
        ), f"Unexpected BigQuery entity window for {case_name}:\n{win_rendered.sql}"
    else:
        assert (
            win_rendered.sql.lower().count("fct_accounts") == expected_win_scans
        ), f"Expected {expected_win_scans} scans for {case_name}:\n{win_rendered.sql}"
        assert "OVER (" in win_rendered.sql.upper(), f"Expected window OVER () for {case_name}:\n{win_rendered.sql}"
        assert win_rendered.sql.upper().count("INNER JOIN") < base_rendered.sql.upper().count(
            "INNER JOIN"
        ), f"Expected fewer INNER JOINs for {case_name}:\n{win_rendered.sql}"

    base_df = sql_client.query(base_rendered.sql, sql_bind_parameter_set=base_rendered.bind_parameter_set)
    win_df = sql_client.query(win_rendered.sql, sql_bind_parameter_set=win_rendered.bind_parameter_set)
    assert_data_tables_equal(
        actual=win_df,
        expected=base_df,
        compare_names_using_lowercase=True,
        sort_columns=False,
    )


def test_visitor_copy_preconditions_fallbacks_and_postgres_alias_safety(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
) -> None:
    """Verify `.copy()`, all functional-dependency & volatility fallbacks, and Postgres 63-byte alias safety."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    visitor = DataflowNodeToSqlSubqueryVisitor(
        column_association_resolver=fixture.column_association_resolver,
        semantic_manifest_lookup=fixture.semantic_manifest_lookup,
        use_window_function_for_semi_additive=True,
    )
    copied = visitor.copy()
    source = fixture.read_node_mapping["accounts_source"]
    source_ds = copied.get_output_data_set(source)

    local_ds_day = TimeDimensionSpec(
        element_name="ds",
        entity_links=(),
        time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.DAY),
    )
    local_ds_week = TimeDimensionSpec(
        element_name="ds",
        entity_links=(),
        time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.WEEK),
    )
    local_ds_month = TimeDimensionSpec(
        element_name="ds",
        entity_links=(),
        time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.MONTH),
    )
    local_ds_month_named = TimeDimensionSpec(
        element_name="ds_month",
        entity_links=(),
        time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.MONTH),
    )
    joined_ds_day = TimeDimensionSpec(
        element_name="ds",
        entity_links=(EntityReference("user"),),
        time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.DAY),
    )
    custom_ds_spec = TimeDimensionSpec(
        element_name="ds",
        entity_links=(),
        time_granularity=ExpandedTimeGranularity(name="alien_day", base_granularity=TimeGranularity.DAY),
    )
    date_part_spec = TimeDimensionSpec(
        element_name="ds",
        entity_links=(),
        time_granularity=None,
        date_part=DatePart.MONTH,
    )
    unrelated_local_spec = TimeDimensionSpec(
        element_name="created_at",
        entity_links=(),
        time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.MONTH),
    )
    metric_time_week = TimeDimensionSpec(
        element_name=METRIC_TIME_ELEMENT_NAME,
        entity_links=(),
        time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.WEEK),
    )

    # 1. Copied visitor renders single-pass window for valid local node.
    valid_node = SemiAdditiveJoinNode.create(
        parent_node=source,
        entity_references=(EntityReference("user"),),
        time_dimension_spec=local_ds_day,
        agg_by_function=AggregationType.MAX,
        queried_time_dimension_spec=None,
    )
    win_ds = copied.get_output_data_set(valid_node)
    assert len(win_ds.checked_sql_select_node.join_descs) == 0
    assert win_ds.checked_sql_select_node.where is not None

    # 2. Functional-dependency fallbacks: non-local, finer grain, WEEK->MONTH, custom grain, date_part,
    #    unrelated local dim, and `metric_time` without matching `MetricTimeDimensionTransformNode`.
    for bad_node in (
        SemiAdditiveJoinNode.create(
            parent_node=source,
            entity_references=(EntityReference("user"),),
            time_dimension_spec=local_ds_day,
            agg_by_function=AggregationType.MAX,
            queried_time_dimension_spec=joined_ds_day,
        ),
        SemiAdditiveJoinNode.create(
            parent_node=source,
            entity_references=(),
            time_dimension_spec=local_ds_month_named,
            agg_by_function=AggregationType.MIN,
            queried_time_dimension_spec=local_ds_day,
        ),
        SemiAdditiveJoinNode.create(
            parent_node=source,
            entity_references=(),
            time_dimension_spec=local_ds_week,
            agg_by_function=AggregationType.MAX,
            queried_time_dimension_spec=local_ds_month,
        ),
        SemiAdditiveJoinNode.create(
            parent_node=source,
            entity_references=(),
            time_dimension_spec=local_ds_day,
            agg_by_function=AggregationType.MAX,
            queried_time_dimension_spec=custom_ds_spec,
        ),
        SemiAdditiveJoinNode.create(
            parent_node=source,
            entity_references=(),
            time_dimension_spec=local_ds_day,
            agg_by_function=AggregationType.MAX,
            queried_time_dimension_spec=date_part_spec,
        ),
        SemiAdditiveJoinNode.create(
            parent_node=source,
            entity_references=(),
            time_dimension_spec=local_ds_day,
            agg_by_function=AggregationType.MAX,
            queried_time_dimension_spec=unrelated_local_spec,
        ),
        SemiAdditiveJoinNode.create(
            parent_node=source,
            entity_references=(),
            time_dimension_spec=local_ds_day,
            agg_by_function=AggregationType.MAX,
            queried_time_dimension_spec=metric_time_week,
        ),
        SemiAdditiveJoinNode.create(
            parent_node=source,
            entity_references=(),
            time_dimension_spec=custom_ds_spec,
            agg_by_function=AggregationType.MAX,
            queried_time_dimension_spec=local_ds_month,
        ),
        SemiAdditiveJoinNode.create(
            parent_node=source,
            entity_references=(),
            time_dimension_spec=joined_ds_day,
            agg_by_function=AggregationType.MAX,
            queried_time_dimension_spec=local_ds_month,
        ),
    ):
        assert not can_use_window_function_for_semi_additive(bad_node, source_ds), bad_node.description

    # 2b. BigQuery dialect gate: entity-partitioned semi-additive falls back (cannot prove non-FLOAT64),
    #     while global / time-partitioned remains eligible; `CAST(user_id AS FLOAT64)` retains self-join.
    assert not can_use_window_function_for_semi_additive(valid_node, source_ds, sql_engine_type=SqlEngine.BIGQUERY)
    global_bq_node = SemiAdditiveJoinNode.create(
        parent_node=source,
        entity_references=(),
        time_dimension_spec=local_ds_day,
        agg_by_function=AggregationType.MIN,
        queried_time_dimension_spec=None,
    )
    assert can_use_window_function_for_semi_additive(global_bq_node, source_ds, sql_engine_type=SqlEngine.BIGQUERY)

    bq_float_ds = SqlDataSet(
        instance_set=InstanceSet(
            time_dimension_instances=(
                TimeDimensionInstance(
                    associated_columns=(ColumnAssociation("ds__day"),),
                    defined_from=(SemanticModelElementReference("accounts_source", "ds"),),
                    spec=local_ds_day,
                ),
            ),
            entity_instances=(
                EntityInstance(
                    associated_columns=(ColumnAssociation("user"),),
                    defined_from=(SemanticModelElementReference("accounts_source", "user"),),
                    spec=EntitySpec(element_name="user", entity_links=()),
                ),
            ),
            simple_metric_input_instances=(
                SimpleMetricInputInstance(
                    associated_columns=(ColumnAssociation("__current_account_balance_by_user"),),
                    defined_from=(SemanticModelElementReference("accounts_source", "account_balance"),),
                    spec=SimpleMetricInputSpec(element_name="current_account_balance_by_user"),
                    aggregation_state=AggregationState.NON_AGGREGATED,
                ),
            ),
        ),
        sql_select_node=SqlSelectStatementNode.create(
            description="read_bq_float_entity",
            select_columns=(
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(SqlColumnReference("src", "ds")),
                    column_alias="ds__day",
                ),
                SqlSelectColumn(
                    expr=SqlStringExpression.create(
                        sql_expr="CAST(user_id AS FLOAT64)",
                        requires_parenthesis=False,
                    ),
                    column_alias="user",
                ),
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(SqlColumnReference("src", "account_balance")),
                    column_alias="__current_account_balance_by_user",
                ),
            ),
            from_source=SqlTableNode.create(SqlTable(schema_name="demo", table_name="fct_accounts")),
            from_source_alias="src",
        ),
    )
    bq_float_saj = SemiAdditiveJoinNode.create(
        parent_node=ReadSqlSourceNode.create(bq_float_ds),
        entity_references=(EntityReference("user"),),
        time_dimension_spec=local_ds_day,
        agg_by_function=AggregationType.MAX,
        queried_time_dimension_spec=None,
    )
    bq_float_sql = (
        BigQuerySqlPlanRenderer()
        .render_sql_plan(
            fixture.dataflow_to_sql_converter.convert_to_sql_plan(
                sql_engine_type=SqlEngine.BIGQUERY,
                dataflow_plan_node=bq_float_saj,
                optimization_level=SqlOptimizationLevel.O5,
                use_window_function_for_semi_additive=True,
            ).sql_plan
        )
        .sql
    )
    assert "PARTITION BY" not in bq_float_sql.upper(), f"Unexpected BigQuery FLOAT64 PARTITION BY:\n{bq_float_sql}"
    assert "INNER JOIN" in bq_float_sql.upper(), f"Expected BigQuery self-join fallback:\n{bq_float_sql}"

    # 2c. Deeply nested OR filters must never raise RecursionError (including on minimum-supported sqlglot 20.0.0).
    deep_nested_or_sql = " OR ".join(f"(user = {idx}" for idx in range(55)) + ")" * 55
    assert is_deterministic_sql_expr(deep_nested_or_sql) in (True, False)

    # 3. `JoinOverTimeRangeNode` and `JoinToTimeSpineNode` ancestors must fall back when `queried_time_dimension_spec` is set.
    jotr_parent = JoinOverTimeRangeNode.create(
        parent_node=source,
        queried_agg_time_dimension_specs=(local_ds_day,),
        window=None,
        grain_to_date=None,
    )
    jts_parent = JoinToTimeSpineNode.create(
        metric_source_node=source,
        time_spine_node=source,
        requested_agg_time_dimension_specs=(local_ds_day,),
        join_on_time_dimension_spec=local_ds_day,
        join_type=SqlJoinType.INNER,
    )
    for time_join_parent in (jotr_parent, jts_parent):
        saj_over_join = SemiAdditiveJoinNode.create(
            parent_node=time_join_parent,
            entity_references=(),
            time_dimension_spec=local_ds_day,
            agg_by_function=AggregationType.MIN,
            queried_time_dimension_spec=local_ds_month,
        )
        assert not can_use_window_function_for_semi_additive(saj_over_join, source_ds)

    # 4. PostgreSQL 63-byte truncation & explicit `__mf_sa_win` alias collision safety.
    long_63_byte_col = "account_balance_effective_snapshot_timestamp_for_reporting__day"
    assert len(long_63_byte_col.encode("utf-8")) == 63
    win_alias_long = select_safe_window_column_alias((long_63_byte_col, "user"))
    assert len(win_alias_long.encode("utf-8")) <= 63
    assert win_alias_long.encode("utf-8")[:63] != long_63_byte_col.encode("utf-8")[:63]

    win_alias_colliding = select_safe_window_column_alias(("ds__day", "__mf_sa_win", "__mf_sa_win_0"))
    assert win_alias_colliding == "__mf_sa_win_1"


@pytest.mark.duckdb_only
def test_compiled_semi_additive_window_ties_nulls_and_volatile_filter_in_duckdb(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
    sql_client: SqlClient,
    create_source_tables: bool,
) -> None:
    """Compile real `SemiAdditiveJoinNode` plans over a DuckDB table for ties, NULLs, global OVER (), and volatile filters."""
    fixture = mf_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST]
    table_name = "mf_test_semi_additive_compiled_edges"
    seq_name = "mf_test_sa_volatile_seq"
    sql_client.execute(f"DROP TABLE IF EXISTS {table_name}")
    sql_client.execute(f"DROP SEQUENCE IF EXISTS {seq_name}")
    try:
        sql_client.execute(
            f"""
            CREATE TABLE {table_name} (
                ds DATE,
                user_id INTEGER,
                account_balance INTEGER
            )
            """
        )
        # - user=1: two tied rows at MAX(ds)='2020-01-03' (both must be kept: 200 + 250 = 450)
        # - user=2: one NULL ds row (excluded) and one valid row (300)
        # - user=3: all NULL ds rows (entire user excluded)
        # - user=NULL: valid ds='2020-01-10' (excluded when partitioning by user; kept if global MIN/MAX)
        sql_client.execute(
            f"""
            INSERT INTO {table_name} VALUES
                (DATE '2020-01-01', 1, 100),
                (DATE '2020-01-03', 1, 200),
                (DATE '2020-01-03', 1, 250),
                (NULL, 2, 999),
                (DATE '2020-01-02', 2, 300),
                (NULL, 3, 400),
                (DATE '2020-01-10', NULL, 500)
            """
        )

        ds_spec = TimeDimensionSpec(
            element_name="ds",
            entity_links=(),
            time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.DAY),
        )
        user_spec = EntitySpec(element_name="user", entity_links=())
        smi_spec = SimpleMetricInputSpec(element_name="current_account_balance_by_user")
        model_ref = SemanticModelReference(semantic_model_name="accounts_source")

        edge_ds = SqlDataSet(
            instance_set=InstanceSet(
                time_dimension_instances=(
                    TimeDimensionInstance(
                        associated_columns=(ColumnAssociation("ds__day"),),
                        defined_from=(SemanticModelElementReference(model_ref.semantic_model_name, "ds"),),
                        spec=ds_spec,
                    ),
                ),
                entity_instances=(
                    EntityInstance(
                        associated_columns=(ColumnAssociation("user"),),
                        defined_from=(SemanticModelElementReference(model_ref.semantic_model_name, "user"),),
                        spec=user_spec,
                    ),
                ),
                simple_metric_input_instances=(
                    SimpleMetricInputInstance(
                        associated_columns=(ColumnAssociation("__current_account_balance_by_user"),),
                        defined_from=(SemanticModelElementReference(model_ref.semantic_model_name, "account_balance"),),
                        spec=smi_spec,
                        aggregation_state=AggregationState.NON_AGGREGATED,
                    ),
                ),
            ),
            sql_select_node=SqlSelectStatementNode.create(
                description="read_edge_table",
                select_columns=(
                    SqlSelectColumn(
                        expr=SqlColumnReferenceExpression.create(SqlColumnReference("src", "ds")),
                        column_alias="ds__day",
                    ),
                    SqlSelectColumn(
                        expr=SqlColumnReferenceExpression.create(SqlColumnReference("src", "user_id")),
                        column_alias="user",
                    ),
                    SqlSelectColumn(
                        expr=SqlColumnReferenceExpression.create(SqlColumnReference("src", "account_balance")),
                        column_alias="__current_account_balance_by_user",
                    ),
                ),
                from_source=SqlTableNode.create(SqlTable(schema_name=None, table_name=table_name)),
                from_source_alias="src",
            ),
        )
        read_node = ReadSqlSourceNode.create(edge_ds)

        # 1. Entity-partitioned MAX(ds) compiled through SemiAdditiveJoinNode -> AggregateSimpleMetricInputsNode.
        saj_entity = SemiAdditiveJoinNode.create(
            parent_node=read_node,
            entity_references=(EntityReference("user"),),
            time_dimension_spec=ds_spec,
            agg_by_function=AggregationType.MAX,
            queried_time_dimension_spec=None,
        )
        agg_entity = AggregateSimpleMetricInputsNode.create(
            parent_node=saj_entity,
            null_fill_value_mapping=NullFillValueMapping.create({"current_account_balance_by_user": None}),
        )
        base_sql = (
            DuckDbSqlPlanRenderer()
            .render_sql_plan(
                fixture.dataflow_to_sql_converter.convert_to_sql_plan(
                    sql_engine_type=SqlEngine.DUCKDB,
                    dataflow_plan_node=agg_entity,
                    optimization_level=SqlOptimizationLevel.O5,
                    use_window_function_for_semi_additive=False,
                ).sql_plan
            )
            .sql
        )
        win_sql = (
            DuckDbSqlPlanRenderer()
            .render_sql_plan(
                fixture.dataflow_to_sql_converter.convert_to_sql_plan(
                    sql_engine_type=SqlEngine.DUCKDB,
                    dataflow_plan_node=agg_entity,
                    optimization_level=SqlOptimizationLevel.O5,
                    use_window_function_for_semi_additive=True,
                ).sql_plan
            )
            .sql
        )
        assert "OVER (" in win_sql.upper()
        assert "IS NOT NULL" in win_sql.upper()
        assert win_sql.lower().count(table_name) == 1
        assert_data_tables_equal(
            actual=sql_client.query(win_sql),
            expected=sql_client.query(base_sql),
            compare_names_using_lowercase=True,
            allow_empty=False,
        )

        # 2. Global MIN(ds) OVER () compiled through SemiAdditiveJoinNode.
        saj_global = SemiAdditiveJoinNode.create(
            parent_node=read_node,
            entity_references=(),
            time_dimension_spec=ds_spec,
            agg_by_function=AggregationType.MIN,
            queried_time_dimension_spec=None,
        )
        base_global_sql = (
            DuckDbSqlPlanRenderer()
            .render_sql_plan(
                fixture.dataflow_to_sql_converter.convert_to_sql_plan(
                    sql_engine_type=SqlEngine.DUCKDB,
                    dataflow_plan_node=saj_global,
                    optimization_level=SqlOptimizationLevel.O5,
                    use_window_function_for_semi_additive=False,
                ).sql_plan
            )
            .sql
        )
        win_global_sql = (
            DuckDbSqlPlanRenderer()
            .render_sql_plan(
                fixture.dataflow_to_sql_converter.convert_to_sql_plan(
                    sql_engine_type=SqlEngine.DUCKDB,
                    dataflow_plan_node=saj_global,
                    optimization_level=SqlOptimizationLevel.O5,
                    use_window_function_for_semi_additive=True,
                ).sql_plan
            )
            .sql
        )
        assert "OVER ()" in win_global_sql.upper()
        assert win_global_sql.lower().count(table_name) == 1
        assert_data_tables_equal(
            actual=sql_client.query(win_global_sql),
            expected=sql_client.query(base_global_sql),
            compare_names_using_lowercase=True,
            allow_empty=False,
        )

        # 3. Volatile parent filter (`WHERE nextval(...) % 2 = 1`) must fall back to self-join so evaluation
        #    multiplicity and output remain identical to baseline!
        sql_client.execute(f"CREATE SEQUENCE {seq_name} START 1")
        wf_volatile = WhereFilterNode.create(
            parent_node=read_node,
            filter_specs=(
                WhereFilterSpec(
                    where_sql=f"nextval('{seq_name}') % 2 = 1",
                    bind_parameters=SqlBindParameterSet(),
                    element_set=GroupByItemSet(),
                ),
            ),
            always_apply=False,
        )
        saj_volatile = SemiAdditiveJoinNode.create(
            parent_node=wf_volatile,
            entity_references=(),
            time_dimension_spec=ds_spec,
            agg_by_function=AggregationType.MAX,
            queried_time_dimension_spec=None,
        )
        vol_base_sql = (
            DuckDbSqlPlanRenderer()
            .render_sql_plan(
                fixture.dataflow_to_sql_converter.convert_to_sql_plan(
                    sql_engine_type=SqlEngine.DUCKDB,
                    dataflow_plan_node=saj_volatile,
                    optimization_level=SqlOptimizationLevel.O5,
                    use_window_function_for_semi_additive=False,
                ).sql_plan
            )
            .sql
        )
        vol_win_sql = (
            DuckDbSqlPlanRenderer()
            .render_sql_plan(
                fixture.dataflow_to_sql_converter.convert_to_sql_plan(
                    sql_engine_type=SqlEngine.DUCKDB,
                    dataflow_plan_node=saj_volatile,
                    optimization_level=SqlOptimizationLevel.O5,
                    use_window_function_for_semi_additive=True,
                ).sql_plan
            )
            .sql
        )
        assert "OVER (" not in vol_win_sql.upper(), f"Expected volatile parent fallback:\n{vol_win_sql}"

        sql_client.execute(f"DROP SEQUENCE IF EXISTS {seq_name}")
        sql_client.execute(f"CREATE SEQUENCE {seq_name} START 1")
        df_vol_base = sql_client.query(vol_base_sql)
        base_seq = sql_client.query(f"SELECT nextval('{seq_name}') AS v").rows[0][0]

        sql_client.execute(f"DROP SEQUENCE IF EXISTS {seq_name}")
        sql_client.execute(f"CREATE SEQUENCE {seq_name} START 1")
        df_vol_win = sql_client.query(vol_win_sql)
        win_seq = sql_client.query(f"SELECT nextval('{seq_name}') AS v").rows[0][0]

        assert base_seq == win_seq
        assert_data_tables_equal(
            actual=df_vol_win, expected=df_vol_base, compare_names_using_lowercase=True, allow_empty=True
        )

        # 4. Shared volatile CTE under O5 (`DataflowNodeToSqlCteVisitor`): two `SemiAdditiveJoinNode`s sharing
        #    the same volatile `WhereFilterNode` under `CombineAggregatedOutputsNode` extract `wf_*_cte` at O5.
        #    The determinism visitor must inspect referenced CTE definitions and fall back cleanly on both branches.
        saj_shared_vol_min = SemiAdditiveJoinNode.create(
            parent_node=wf_volatile,
            entity_references=(),
            time_dimension_spec=ds_spec,
            agg_by_function=AggregationType.MIN,
            queried_time_dimension_spec=None,
        )
        agg_shared_vol_max = AggregateSimpleMetricInputsNode.create(
            parent_node=saj_volatile,
            null_fill_value_mapping=NullFillValueMapping.create({"current_account_balance_by_user": None}),
        )
        agg_shared_vol_min = AggregateSimpleMetricInputsNode.create(
            parent_node=saj_shared_vol_min,
            null_fill_value_mapping=NullFillValueMapping.create({"current_account_balance_by_user": None}),
        )
        combined_shared_vol = CombineAggregatedOutputsNode.create(
            parent_nodes=(agg_shared_vol_max, agg_shared_vol_min),
        )
        shared_vol_win_sql = (
            DuckDbSqlPlanRenderer()
            .render_sql_plan(
                fixture.dataflow_to_sql_converter.convert_to_sql_plan(
                    sql_engine_type=SqlEngine.DUCKDB,
                    dataflow_plan_node=combined_shared_vol,
                    optimization_level=SqlOptimizationLevel.O5,
                    use_window_function_for_semi_additive=True,
                ).sql_plan
            )
            .sql
        )
        assert "WITH " in shared_vol_win_sql.upper(), f"Expected O5 shared CTE:\n{shared_vol_win_sql}"
        assert "OVER (" not in shared_vol_win_sql.upper(), f"Expected O5 volatile CTE fallback:\n{shared_vol_win_sql}"

        # 5. Deeply nested OR filter (55 right-nested ORs): triggers RecursionError inside sqlglot 20.0.0's parser;
        #    must fall back cleanly without aborting compilation and match baseline results in DuckDB.
        deep_or_where = WhereFilterNode.create(
            parent_node=read_node,
            filter_specs=(
                WhereFilterSpec(
                    where_sql=" OR ".join(f"(user = {idx}" for idx in range(55)) + ")" * 55,
                    bind_parameters=SqlBindParameterSet(),
                    element_set=GroupByItemSet(),
                ),
            ),
            always_apply=False,
        )
        saj_deep_or = SemiAdditiveJoinNode.create(
            parent_node=deep_or_where,
            entity_references=(EntityReference("user"),),
            time_dimension_spec=ds_spec,
            agg_by_function=AggregationType.MAX,
            queried_time_dimension_spec=None,
        )
        deep_or_base_sql = (
            DuckDbSqlPlanRenderer()
            .render_sql_plan(
                fixture.dataflow_to_sql_converter.convert_to_sql_plan(
                    sql_engine_type=SqlEngine.DUCKDB,
                    dataflow_plan_node=saj_deep_or,
                    optimization_level=SqlOptimizationLevel.O5,
                    use_window_function_for_semi_additive=False,
                ).sql_plan
            )
            .sql
        )
        deep_or_win_sql = (
            DuckDbSqlPlanRenderer()
            .render_sql_plan(
                fixture.dataflow_to_sql_converter.convert_to_sql_plan(
                    sql_engine_type=SqlEngine.DUCKDB,
                    dataflow_plan_node=saj_deep_or,
                    optimization_level=SqlOptimizationLevel.O5,
                    use_window_function_for_semi_additive=True,
                ).sql_plan
            )
            .sql
        )
        assert_data_tables_equal(
            actual=sql_client.query(deep_or_win_sql),
            expected=sql_client.query(deep_or_base_sql),
            compare_names_using_lowercase=True,
            allow_empty=False,
        )
    finally:
        sql_client.execute(f"DROP TABLE IF EXISTS {table_name}")
        sql_client.execute(f"DROP SEQUENCE IF EXISTS {seq_name}")
