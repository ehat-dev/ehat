from __future__ import annotations

import logging
from collections import Counter

import duckdb
import pytest
from _pytest.fixtures import FixtureRequest
from metricflow_semantics.sql.sql_exprs import (
    SqlColumnReference,
    SqlColumnReferenceExpression,
    SqlComparison,
    SqlComparisonExpression,
    SqlIntegerExpression,
    SqlStringExpression,
)
from metricflow_semantics.sql.sql_join_type import SqlJoinType
from metricflow_semantics.sql.sql_table import SqlTable
from metricflow_semantics.test_helpers.config_helpers import MetricFlowTestConfiguration
from metricflow_semantics.toolkit.string_helpers import mf_dedent
from typing_extensions import override

from metricflow.sql.optimizer.column_pruning.column_pruner import SqlColumnPrunerOptimizer
from metricflow.sql.optimizer.column_pruning.cte_mapping_lookup_builder import SqlCteAliasMappingLookupBuilderVisitor
from metricflow.sql.optimizer.column_pruning.required_column_aliases import SqlMapRequiredColumnAliasesVisitor
from metricflow.sql.render.sql_plan_renderer import DefaultSqlPlanRenderer, SqlPlanRenderer
from metricflow.sql.sql_cte_node import SqlCteNode
from metricflow.sql.sql_plan import (
    SqlPlan,
    SqlPlanNode,
    SqlSelectColumn,
)
from metricflow.sql.sql_select_node import SqlJoinDescription, SqlSelectStatementNode
from metricflow.sql.sql_table_node import SqlTableNode
from tests_metricflow.sql.optimizer.check_optimizer import assert_optimizer_result_snapshot_equal

logger = logging.getLogger(__name__)


@pytest.fixture
def column_pruner() -> SqlColumnPrunerOptimizer:  # noqa: D103
    return SqlColumnPrunerOptimizer()


@pytest.fixture
def sql_plan_renderer() -> SqlPlanRenderer:  # noqa: D103
    return DefaultSqlPlanRenderer()


def test_no_pruning(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    column_pruner: SqlColumnPrunerOptimizer,
    sql_plan_renderer: DefaultSqlPlanRenderer,
) -> None:
    """Tests a case where no pruning should occur for a CTE."""
    select_statement = SqlSelectStatementNode.create(
        description="Top-level SELECT",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="cte_source_0_alias", column_name="cte_source_0__col_0")
                ),
                column_alias="top_level__col_0",
            ),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="cte_source_0")),
        from_source_alias="cte_source_0_alias",
        cte_sources=(
            SqlCteNode.create(
                cte_alias="cte_source_0",
                select_statement=SqlSelectStatementNode.create(
                    description="CTE source 0",
                    select_columns=(
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="test_table_alias", column_name="col_0")
                            ),
                            column_alias="cte_source_0__col_0",
                        ),
                    ),
                    from_source=SqlTableNode.create(
                        sql_table=SqlTable(schema_name="test_schema", table_name="test_table")
                    ),
                    from_source_alias="test_table_alias",
                ),
            ),
        ),
    )
    assert_optimizer_result_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        optimizer=column_pruner,
        sql_plan_renderer=sql_plan_renderer,
        select_statement=select_statement,
    )


def test_simple_pruning(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    column_pruner: SqlColumnPrunerOptimizer,
    sql_plan_renderer: DefaultSqlPlanRenderer,
) -> None:
    """Tests the simplest case of pruning a CTE where a query depends on a CTE, and that CTE is pruned."""
    select_statement = SqlSelectStatementNode.create(
        description="Top-level SELECT",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="cte_source_0_alias", column_name="cte_source_0__col_0")
                ),
                column_alias="top_level__col_0",
            ),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="cte_source_0")),
        from_source_alias="cte_source_0_alias",
        cte_sources=(
            SqlCteNode.create(
                cte_alias="cte_source_0",
                select_statement=SqlSelectStatementNode.create(
                    description="CTE source 0",
                    select_columns=(
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="test_table_alias", column_name="col_0")
                            ),
                            column_alias="cte_source_0__col_0",
                        ),
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="test_table_alias", column_name="col_0")
                            ),
                            column_alias="cte_source_0__col_1",
                        ),
                    ),
                    from_source=SqlTableNode.create(
                        sql_table=SqlTable(schema_name="test_schema", table_name="test_table")
                    ),
                    from_source_alias="test_table_alias",
                ),
            ),
        ),
    )
    assert_optimizer_result_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        optimizer=column_pruner,
        sql_plan_renderer=sql_plan_renderer,
        select_statement=select_statement,
    )


def test_nested_pruning(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    column_pruner: SqlColumnPrunerOptimizer,
    sql_plan_renderer: DefaultSqlPlanRenderer,
) -> None:
    """Tests the case of pruning a CTE where a query depends on a CTE, and that CTE depends on another CTE."""
    select_statement = SqlSelectStatementNode.create(
        description="Top-level SELECT",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="cte_source_1_alias", column_name="cte_source_1__col_0")
                ),
                column_alias="top_level__col_0",
            ),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="cte_source_1")),
        from_source_alias="cte_source_1_alias",
        cte_sources=(
            SqlCteNode.create(
                cte_alias="cte_source_0",
                select_statement=SqlSelectStatementNode.create(
                    description="CTE source 0",
                    select_columns=(
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="test_table_alias", column_name="col_0")
                            ),
                            column_alias="cte_source_0__col_0",
                        ),
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="test_table_alias", column_name="col_1")
                            ),
                            column_alias="cte_source_0__col_1",
                        ),
                    ),
                    from_source=SqlTableNode.create(
                        sql_table=SqlTable(schema_name="test_schema", table_name="test_table")
                    ),
                    from_source_alias="test_table_alias",
                ),
            ),
            SqlCteNode.create(
                cte_alias="cte_source_1",
                select_statement=SqlSelectStatementNode.create(
                    description="CTE source 1",
                    select_columns=(
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(
                                    table_alias="cte_source_0_alias", column_name="cte_source_0__col_0"
                                )
                            ),
                            column_alias="cte_source_1__col_0",
                        ),
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(
                                    table_alias="cte_source_0_alias", column_name="cte_source_0__col_0"
                                )
                            ),
                            column_alias="cte_source_1__col_1",
                        ),
                    ),
                    from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="cte_source_0")),
                    from_source_alias="cte_source_0_alias",
                ),
            ),
        ),
    )

    assert_optimizer_result_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        optimizer=column_pruner,
        sql_plan_renderer=sql_plan_renderer,
        select_statement=select_statement,
    )


def test_multi_child_pruning(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    column_pruner: SqlColumnPrunerOptimizer,
    sql_plan_renderer: DefaultSqlPlanRenderer,
) -> None:
    """Tests the case of pruning a CTE where difference sources depend on the same CTE."""
    select_statement = SqlSelectStatementNode.create(
        description="Top-level SELECT",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="cte_source_0_alias", column_name="cte_source_0__col_0")
                ),
                column_alias="top_level__col_0",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="right_source_alias", column_name="right_source__col_1")
                ),
                column_alias="top_level__col_1",
            ),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="cte_source_0")),
        from_source_alias="cte_source_0_alias",
        join_descs=(
            SqlJoinDescription(
                right_source=SqlSelectStatementNode.create(
                    description="Joined sub-query",
                    select_columns=(
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(
                                    table_alias="cte_source_0_alias_in_right_source", column_name="cte_source_0__col_0"
                                )
                            ),
                            column_alias="right_source__col_0",
                        ),
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(
                                    table_alias="cte_source_0_alias_in_right_source", column_name="cte_source_0__col_1"
                                )
                            ),
                            column_alias="right_source__col_1",
                        ),
                    ),
                    from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="cte_source_0")),
                    from_source_alias="cte_source_0_alias_in_right_source",
                ),
                right_source_alias="right_source_alias",
                on_condition=SqlComparisonExpression.create(
                    left_expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="cte_source_0_alias", column_name="cte_source_0__col_1")
                    ),
                    comparison=SqlComparison.EQUALS,
                    right_expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="right_source_alias", column_name="right_source__col_1")
                    ),
                ),
                join_type=SqlJoinType.INNER,
            ),
        ),
        cte_sources=(
            SqlCteNode.create(
                cte_alias="cte_source_0",
                select_statement=SqlSelectStatementNode.create(
                    description="CTE source 0",
                    select_columns=(
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="test_table_alias", column_name="col_0")
                            ),
                            column_alias="cte_source_0__col_0",
                        ),
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="test_table_alias", column_name="col_1")
                            ),
                            column_alias="cte_source_0__col_1",
                        ),
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="test_table_alias", column_name="col_1")
                            ),
                            column_alias="cte_source_0__col_2",
                        ),
                    ),
                    from_source=SqlTableNode.create(
                        sql_table=SqlTable(schema_name="test_schema", table_name="test_table")
                    ),
                    from_source_alias="test_table_alias",
                ),
            ),
        ),
    )

    assert_optimizer_result_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        optimizer=column_pruner,
        sql_plan_renderer=sql_plan_renderer,
        select_statement=select_statement,
    )


def test_common_cte_aliases_in_nested_query(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    column_pruner: SqlColumnPrunerOptimizer,
    sql_plan_renderer: DefaultSqlPlanRenderer,
) -> None:
    """Test the case where a CTE defined in the top-level SELECT has the same name as a CTE in a sub-query ."""
    top_level_select_ctes = (
        SqlCteNode.create(
            cte_alias="cte_source",
            select_statement=SqlSelectStatementNode.create(
                description="CTE source",
                select_columns=(
                    SqlSelectColumn(
                        expr=SqlColumnReferenceExpression.create(
                            col_ref=SqlColumnReference(table_alias="test_table_alias", column_name="col_0")
                        ),
                        column_alias="cte_source__col_0",
                    ),
                    SqlSelectColumn(
                        expr=SqlColumnReferenceExpression.create(
                            col_ref=SqlColumnReference(table_alias="test_table_alias", column_name="col_1")
                        ),
                        column_alias="cte_source__col_1",
                    ),
                ),
                from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="test_schema", table_name="test_table")),
                from_source_alias="test_table_alias",
            ),
        ),
    )
    from_sub_query_ctes = (
        SqlCteNode.create(
            cte_alias="cte_source",
            select_statement=SqlSelectStatementNode.create(
                description="CTE source",
                select_columns=(
                    SqlSelectColumn(
                        expr=SqlColumnReferenceExpression.create(
                            col_ref=SqlColumnReference(table_alias="test_table_alias", column_name="col_0")
                        ),
                        column_alias="cte_source__col_0",
                    ),
                    SqlSelectColumn(
                        expr=SqlColumnReferenceExpression.create(
                            col_ref=SqlColumnReference(table_alias="test_table_alias", column_name="col_1")
                        ),
                        column_alias="cte_source__col_1",
                    ),
                ),
                from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="test_schema", table_name="test_table")),
                from_source_alias="test_table_alias",
            ),
        ),
    )

    top_level_select = SqlSelectStatementNode.create(
        description="top_level_select",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="from_source_alias", column_name="from_source__col_0")
                ),
                column_alias="top_level__col_0",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="right_source_alias", column_name="right_source__col_1")
                ),
                column_alias="top_level__col_1",
            ),
        ),
        from_source=SqlSelectStatementNode.create(
            description="from_sub_query",
            select_columns=(
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="from_source_alias", column_name="cte_source__col_0")
                    ),
                    column_alias="from_source__col_0",
                ),
            ),
            from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="cte_source")),
            from_source_alias="from_source_alias",
            cte_sources=from_sub_query_ctes,
        ),
        from_source_alias="from_source_alias",
        join_descs=(
            SqlJoinDescription(
                right_source=SqlSelectStatementNode.create(
                    description="joined_sub_query",
                    select_columns=(
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(
                                    table_alias="from_source_alias", column_name="cte_source__col_1"
                                )
                            ),
                            column_alias="right_source__col_1",
                        ),
                    ),
                    from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="cte_source")),
                    from_source_alias="from_source_alias",
                ),
                right_source_alias="right_source_alias",
                on_condition=SqlComparisonExpression.create(
                    left_expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="from_source_alias", column_name="from_source__col_0")
                    ),
                    comparison=SqlComparison.EQUALS,
                    right_expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="right_source_alias", column_name="right_source__col_1")
                    ),
                ),
                join_type=SqlJoinType.INNER,
            ),
        ),
        cte_sources=top_level_select_ctes,
    )

    assert_optimizer_result_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        optimizer=column_pruner,
        sql_plan_renderer=sql_plan_renderer,
        select_statement=top_level_select,
        expectation_description=mf_dedent(
            """
            In the `from_sub_query`, there is a reference to `cte_source__col_0` in a CTE named `cte_source`. Since
            `from_sub_query` redefines `cte_source`, the column pruner should retain that column in the CTE defined
            in `from_sub_query` but remove the column from the CTE defined in `top_level_select`.
            """
        ),
    )


def test_string_expression(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    column_pruner: SqlColumnPrunerOptimizer,
    sql_plan_renderer: DefaultSqlPlanRenderer,
) -> None:
    """Test a string expression that references a column in the cte."""
    select_statement = SqlSelectStatementNode.create(
        description="Top-level SELECT",
        select_columns=(
            SqlSelectColumn(
                expr=SqlStringExpression.create(sql_expr="cte_source_0__col_0", used_columns=("cte_source_0__col_0",)),
                column_alias="top_level__col_0",
            ),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="cte_source_0")),
        from_source_alias="cte_source_0_alias",
        cte_sources=(
            SqlCteNode.create(
                cte_alias="cte_source_0",
                select_statement=SqlSelectStatementNode.create(
                    description="CTE source 0",
                    select_columns=(
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="test_table_alias", column_name="col_0")
                            ),
                            column_alias="cte_source_0__col_0",
                        ),
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="test_table_alias", column_name="col_0")
                            ),
                            column_alias="cte_source_0__col_1",
                        ),
                    ),
                    from_source=SqlTableNode.create(
                        sql_table=SqlTable(schema_name="test_schema", table_name="test_table")
                    ),
                    from_source_alias="test_table_alias",
                ),
            ),
        ),
    )
    assert_optimizer_result_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        optimizer=column_pruner,
        sql_plan_renderer=sql_plan_renderer,
        select_statement=select_statement,
        expectation_description="`cte_source_0__col_01` should be retained in the CTE.",
    )


def test_column_reference_expression(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    column_pruner: SqlColumnPrunerOptimizer,
    sql_plan_renderer: DefaultSqlPlanRenderer,
) -> None:
    """Test a column reference expression that does not specify a table alias."""
    select_statement = SqlSelectStatementNode.create(
        description="Top-level SELECT",
        select_columns=(
            SqlSelectColumn(
                expr=SqlStringExpression.create(sql_expr="cte_source_0__col_0", used_columns=("cte_source_0__col_0",)),
                column_alias="top_level__col_0",
            ),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="cte_source_0")),
        from_source_alias="cte_source_0_alias",
        cte_sources=(
            SqlCteNode.create(
                cte_alias="cte_source_0",
                select_statement=SqlSelectStatementNode.create(
                    description="CTE source 0",
                    select_columns=(
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="test_table_alias", column_name="col_0")
                            ),
                            column_alias="cte_source_0__col_0",
                        ),
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="test_table_alias", column_name="col_0")
                            ),
                            column_alias="cte_source_0__col_1",
                        ),
                    ),
                    from_source=SqlTableNode.create(
                        sql_table=SqlTable(schema_name="test_schema", table_name="test_table")
                    ),
                    from_source_alias="test_table_alias",
                ),
            ),
        ),
    )
    assert_optimizer_result_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        optimizer=column_pruner,
        sql_plan_renderer=sql_plan_renderer,
        select_statement=select_statement,
        expectation_description="`cte_source_0__col_01` should be retained in the CTE.",
    )


def test_string_expression_without_used_columns_reading_cte(
    column_pruner: SqlColumnPrunerOptimizer,
    sql_plan_renderer: DefaultSqlPlanRenderer,
) -> None:
    """Tests that a SqlStringExpression with used_columns=None propagates all columns into a referenced CTE."""
    select_statement = SqlSelectStatementNode.create(
        description="Top-level SELECT",
        select_columns=(
            SqlSelectColumn(
                expr=SqlStringExpression.create(sql_expr="cte_source_0__col_0 + 1"),
                column_alias="top_level__col_0",
            ),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="cte_source_0")),
        from_source_alias="cte_source_0_alias",
        cte_sources=(
            SqlCteNode.create(
                cte_alias="cte_source_0",
                select_statement=SqlSelectStatementNode.create(
                    description="CTE source 0",
                    select_columns=tuple(
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.from_column_reference("test_table_alias", name),
                            column_alias=f"cte_source_0__{name}",
                        )
                        for name in ("col_0", "col_1")
                    ),
                    from_source=SqlTableNode.create(
                        sql_table=SqlTable(schema_name="test_schema", table_name="test_table")
                    ),
                    from_source_alias="test_table_alias",
                ),
            ),
        ),
    )

    pruned = column_pruner.optimize(select_statement).as_select_node
    assert pruned is not None
    pruned_cte_select = pruned.cte_sources[0].select_statement.as_select_node
    assert pruned_cte_select is not None
    assert [col.column_alias for col in pruned_cte_select.select_columns] == [
        "cte_source_0__col_0",
        "cte_source_0__col_1",
    ]
    assert sql_plan_renderer.render_sql_plan(SqlPlan(pruned)).sql


def test_multi_child_cte_with_cross_join(
    column_pruner: SqlColumnPrunerOptimizer,
) -> None:
    """Tests a shared CTE wrapping a CROSS JOIN where two consumers each need only one side of the join."""
    left_subquery = SqlSelectStatementNode.create(
        description="left_subquery",
        select_columns=(
            SqlSelectColumn.from_column_reference(table_alias="t1", column_name="unused_left"),
            SqlSelectColumn.from_column_reference(table_alias="t1", column_name="col_a"),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="test_schema", table_name="t1")),
        from_source_alias="t1",
    )
    right_subquery = SqlSelectStatementNode.create(
        description="right_subquery",
        select_columns=(
            SqlSelectColumn.from_column_reference(table_alias="t2", column_name="unused_right"),
            SqlSelectColumn.from_column_reference(table_alias="t2", column_name="col_b"),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="test_schema", table_name="t2")),
        from_source_alias="t2",
    )
    cte_node = SqlCteNode.create(
        cte_alias="shared_cte",
        select_statement=SqlSelectStatementNode.create(
            description="shared_cte_select",
            select_columns=(
                SqlSelectColumn.from_column_reference(table_alias="l", column_name="col_a"),
                SqlSelectColumn.from_column_reference(table_alias="r", column_name="col_b"),
            ),
            from_source=left_subquery,
            from_source_alias="l",
            join_descs=(
                SqlJoinDescription(
                    right_source=right_subquery,
                    right_source_alias="r",
                    join_type=SqlJoinType.CROSS_JOIN,
                ),
            ),
        ),
    )
    consumer_a = SqlSelectStatementNode.create(
        description="consumer_a",
        select_columns=(SqlSelectColumn.from_column_reference(table_alias="c_a", column_name="col_a"),),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="shared_cte")),
        from_source_alias="c_a",
    )
    consumer_b = SqlSelectStatementNode.create(
        description="consumer_b",
        select_columns=(SqlSelectColumn.from_column_reference(table_alias="c_b", column_name="col_b"),),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="shared_cte")),
        from_source_alias="c_b",
    )
    top_level = SqlSelectStatementNode.create(
        description="top_level",
        select_columns=(
            SqlSelectColumn.from_column_reference(table_alias="a", column_name="col_a"),
            SqlSelectColumn.from_column_reference(table_alias="b", column_name="col_b"),
        ),
        from_source=consumer_a,
        from_source_alias="a",
        join_descs=(
            SqlJoinDescription(
                right_source=consumer_b,
                right_source_alias="b",
                join_type=SqlJoinType.CROSS_JOIN,
            ),
        ),
        cte_sources=(cte_node,),
    )

    pruned = column_pruner.optimize(top_level).as_select_node
    assert pruned is not None
    pruned_cte_select = pruned.cte_sources[0].select_statement.as_select_node
    assert pruned_cte_select is not None
    assert [col.column_alias for col in pruned_cte_select.select_columns] == ["col_a", "col_b"]
    pruned_left = pruned_cte_select.from_source.as_select_node
    assert pruned_left is not None
    assert [col.column_alias for col in pruned_left.select_columns] == ["col_a"]
    pruned_right = pruned_cte_select.join_descs[0].right_source.as_select_node
    assert pruned_right is not None
    # Because both consumers tag `shared_cte` before it is visited, `unused_right` is pruned cleanly.
    assert [col.column_alias for col in pruned_right.select_columns] == ["col_b"]


def test_unused_cte_does_not_raise(
    column_pruner: SqlColumnPrunerOptimizer,
    sql_plan_renderer: DefaultSqlPlanRenderer,
) -> None:
    """Tests that an unreferenced CTE retains one column instead of raising RuntimeError."""
    unused_cte = SqlCteNode.create(
        cte_alias="unused_cte",
        select_statement=SqlSelectStatementNode.create(
            description="unused_cte_select",
            select_columns=(
                SqlSelectColumn.from_column_reference(table_alias="t_unused", column_name="u0"),
                SqlSelectColumn.from_column_reference(table_alias="t_unused", column_name="u1"),
            ),
            from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="test_schema", table_name="t_unused")),
            from_source_alias="t_unused",
        ),
    )
    top_level = SqlSelectStatementNode.create(
        description="top_level",
        select_columns=(SqlSelectColumn.from_column_reference(table_alias="t", column_name="c0"),),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="test_schema", table_name="t")),
        from_source_alias="t",
        cte_sources=(unused_cte,),
    )

    pruned = column_pruner.optimize(top_level).as_select_node
    assert pruned is not None
    pruned_cte_select = pruned.cte_sources[0].select_statement.as_select_node
    assert pruned_cte_select is not None
    assert [col.column_alias for col in pruned_cte_select.select_columns] == ["u0"]
    assert sql_plan_renderer.render_sql_plan(SqlPlan(pruned)).sql


def test_deep_shared_cte_diamond_does_not_blow_up(
    column_pruner: SqlColumnPrunerOptimizer,
) -> None:
    """Tests a 20-level shared CTE diamond completes in linear time and prunes unused columns."""
    cte_nodes = [
        SqlCteNode.create(
            cte_alias="cte_0",
            select_statement=SqlSelectStatementNode.create(
                description="cte_0",
                select_columns=(
                    SqlSelectColumn.from_column_reference(table_alias="base", column_name="col_keep"),
                    SqlSelectColumn.from_column_reference(table_alias="base", column_name="col_drop"),
                ),
                from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="test_schema", table_name="base")),
                from_source_alias="base",
            ),
        )
    ]
    for level in range(1, 21):
        prev_alias = f"cte_{level - 1}"
        cte_nodes.append(
            SqlCteNode.create(
                cte_alias=f"cte_{level}",
                select_statement=SqlSelectStatementNode.create(
                    description=f"cte_{level}",
                    select_columns=(
                        SqlSelectColumn.from_column_reference(table_alias="l", column_name="col_keep"),
                        SqlSelectColumn.from_column_reference(table_alias="r", column_name="col_drop"),
                    ),
                    from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name=prev_alias)),
                    from_source_alias="l",
                    join_descs=(
                        SqlJoinDescription(
                            right_source=SqlTableNode.create(
                                sql_table=SqlTable(schema_name=None, table_name=prev_alias)
                            ),
                            right_source_alias="r",
                            join_type=SqlJoinType.INNER,
                            on_condition=SqlComparisonExpression.create(
                                left_expr=SqlColumnReferenceExpression.from_column_reference("l", "col_keep"),
                                comparison=SqlComparison.EQUALS,
                                right_expr=SqlColumnReferenceExpression.from_column_reference("r", "col_keep"),
                            ),
                        ),
                    ),
                ),
            )
        )

    class CountingVisitor(SqlMapRequiredColumnAliasesVisitor):
        @override
        def visit_select_statement_node(self, node: SqlSelectStatementNode) -> None:
            visits[node] += 1
            super().visit_select_statement_node(node)

    # Reversing the order lets a definition be visited before its consumers identify the required columns.
    for ordered_ctes in (tuple(cte_nodes), tuple(reversed(cte_nodes))):
        top_level = SqlSelectStatementNode.create(
            description="top_level",
            select_columns=(SqlSelectColumn.from_column_reference(table_alias="final", column_name="col_keep"),),
            from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="cte_20")),
            from_source_alias="final",
            cte_sources=ordered_ctes,
        )

        visits: Counter[SqlPlanNode] = Counter()
        lookup_builder = SqlCteAliasMappingLookupBuilderVisitor()
        top_level.accept(lookup_builder)
        top_level.accept(
            CountingVisitor(
                start_node=top_level,
                required_column_aliases_in_start_node=frozenset({"col_keep"}),
                cte_alias_mapping_lookup=lookup_builder.cte_alias_mapping_lookup,
            )
        )
        # Each definition propagates at most once initially and once when its required set grows.
        assert all(1 <= visits[cte.select_statement] <= 2 for cte in ordered_ctes)

        pruned = column_pruner.optimize(top_level).as_select_node
        assert pruned is not None
        for cte_source in pruned.cte_sources:
            cte_select = cte_source.select_statement.as_select_node
            assert cte_select is not None
            assert [col.column_alias for col in cte_select.select_columns] == ["col_keep"]


def test_out_of_order_cte_revisit_propagates_aliases(
    column_pruner: SqlColumnPrunerOptimizer,
) -> None:
    """Tests that if an earlier CTE references a later CTE, fixpoint re-visit propagates required columns to it."""
    # `cte_consumer` appears before `cte_producer` in `cte_sources`, so reverse traversal visits `cte_producer` first.
    cte_producer = SqlCteNode.create(
        cte_alias="cte_producer",
        select_statement=SqlSelectStatementNode.create(
            description="cte_producer",
            select_columns=(
                SqlSelectColumn.from_column_reference(table_alias="t", column_name="c0"),
                SqlSelectColumn.from_column_reference(table_alias="t", column_name="c1"),
                SqlSelectColumn.from_column_reference(table_alias="t", column_name="c2"),
            ),
            from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="test_schema", table_name="t")),
            from_source_alias="t",
        ),
    )
    cte_consumer = SqlCteNode.create(
        cte_alias="cte_consumer",
        select_statement=SqlSelectStatementNode.create(
            description="cte_consumer",
            select_columns=(
                SqlSelectColumn.from_column_reference(table_alias="p", column_name="c1"),
                SqlSelectColumn.from_column_reference(table_alias="p", column_name="c2"),
            ),
            from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="cte_producer")),
            from_source_alias="p",
        ),
    )
    top_level = SqlSelectStatementNode.create(
        description="top_level",
        select_columns=(SqlSelectColumn.from_column_reference(table_alias="c", column_name="c1"),),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="cte_consumer")),
        from_source_alias="c",
        cte_sources=(cte_consumer, cte_producer),
    )

    pruned = column_pruner.optimize(top_level).as_select_node
    assert pruned is not None
    pruned_consumer = pruned.cte_sources[0].select_statement.as_select_node
    pruned_producer = pruned.cte_sources[1].select_statement.as_select_node
    assert pruned_consumer is not None
    assert pruned_producer is not None
    assert [col.column_alias for col in pruned_consumer.select_columns] == ["c1"]
    assert "c1" in [col.column_alias for col in pruned_producer.select_columns]
    assert "c2" not in [col.column_alias for col in pruned_producer.select_columns]


def test_fallback_consumer_propagates_to_shared_cte_without_column_refs(
    column_pruner: SqlColumnPrunerOptimizer,
    sql_plan_renderer: DefaultSqlPlanRenderer,
) -> None:
    """Shared CTEs must keep their aggregate when one consumer needs a constant and another needs only rows."""
    shared_cte = SqlCteNode.create(
        cte_alias="c",
        select_statement=SqlSelectStatementNode.create(
            description="shared_cte_opaque_agg",
            select_columns=(
                SqlSelectColumn(expr=SqlIntegerExpression.create(1), column_alias="one"),
                SqlSelectColumn(expr=SqlStringExpression.create(sql_expr="SUM(t.x)"), column_alias="total"),
            ),
            from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="t")),
            from_source_alias="t",
        ),
    )
    fallback_consumer = SqlSelectStatementNode.create(
        description="fallback_consumer",
        select_columns=(SqlSelectColumn(expr=SqlIntegerExpression.create(42), column_alias="answer"),),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="c")),
        from_source_alias="b",
    )
    top_level = SqlSelectStatementNode.create(
        description="top_level",
        select_columns=(SqlSelectColumn.from_column_reference(table_alias="a", column_name="one"),),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="c")),
        from_source_alias="a",
        join_descs=(
            SqlJoinDescription(
                right_source=fallback_consumer,
                right_source_alias="s",
                join_type=SqlJoinType.CROSS_JOIN,
            ),
        ),
        cte_sources=(shared_cte,),
    )

    pruned = column_pruner.optimize(top_level)
    pruned_select = pruned.as_select_node
    assert pruned_select is not None
    pruned_cte_select = pruned_select.cte_sources[0].select_statement.as_select_node
    assert pruned_cte_select is not None
    assert [col.column_alias for col in pruned_cte_select.select_columns] == ["one", "total"]

    unpruned_sql = sql_plan_renderer.render_sql_plan(SqlPlan(top_level)).sql
    pruned_sql = sql_plan_renderer.render_sql_plan(SqlPlan(pruned)).sql
    conn = duckdb.connect(":memory:")
    try:
        conn.execute("CREATE TABLE t (x INTEGER)")
        assert conn.execute(pruned_sql).fetchall() == conn.execute(unpruned_sql).fetchall() == [(1,)]
        conn.execute("INSERT INTO t VALUES (10), (20), (30)")
        assert conn.execute(pruned_sql).fetchall() == conn.execute(unpruned_sql).fetchall() == [(1,)]
    finally:
        conn.close()
