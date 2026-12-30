from __future__ import annotations

import logging

import duckdb
import pytest
from _pytest.fixtures import FixtureRequest
from metricflow_semantics.sql.sql_exprs import (
    SqlAggregateFunctionExpression,
    SqlColumnAliasReferenceExpression,
    SqlColumnReference,
    SqlColumnReferenceExpression,
    SqlComparison,
    SqlComparisonExpression,
    SqlExpressionNode,
    SqlFunction,
    SqlIntegerExpression,
    SqlIsNullExpression,
    SqlPercentileExpression,
    SqlPercentileExpressionArgument,
    SqlStringExpression,
    SqlWindowFunction,
    SqlWindowFunctionExpression,
)
from metricflow_semantics.sql.sql_join_type import SqlJoinType
from metricflow_semantics.sql.sql_table import SqlTable
from metricflow_semantics.test_helpers.config_helpers import MetricFlowTestConfiguration
from metricflow_semantics.toolkit.mf_logging.lazy_formattable import LazyFormat

from metricflow.sql.optimizer.column_pruning.column_pruner import (
    SqlColumnPrunerOptimizer,
    SqlColumnPrunerVisitor,
)
from metricflow.sql.optimizer.column_pruning.cte_mapping_lookup_builder import SqlCteAliasMappingLookupBuilderVisitor
from metricflow.sql.optimizer.column_pruning.node_to_column_alias_maping import NodeToColumnAliasMapping
from metricflow.sql.optimizer.column_pruning.required_column_aliases import SqlMapRequiredColumnAliasesVisitor
from metricflow.sql.optimizer.optimization_levels import SqlGenerationOptionSet, SqlOptimizationLevel
from metricflow.sql.render.duckdb_renderer import DuckDbSqlPlanRenderer
from metricflow.sql.render.sql_plan_renderer import DefaultSqlPlanRenderer, SqlPlanRenderer
from metricflow.sql.sql_ctas_node import SqlCreateTableAsNode
from metricflow.sql.sql_plan import (
    SqlPlan,
    SqlPlanNode,
    SqlSelectColumn,
)
from metricflow.sql.sql_select_node import SqlJoinDescription, SqlOrderByDescription, SqlSelectStatementNode
from metricflow.sql.sql_table_node import SqlTableNode
from tests_metricflow.sql.compare_sql_plan import assert_default_rendered_sql_equal

logger = logging.getLogger(__name__)


@pytest.fixture
def column_pruner() -> SqlColumnPrunerOptimizer:  # noqa: D103
    return SqlColumnPrunerOptimizer()


@pytest.fixture
def sql_plan_renderer() -> SqlPlanRenderer:  # noqa: D103
    return DefaultSqlPlanRenderer()


@pytest.fixture
def base_select_statement() -> SqlSelectStatementNode:
    """SELECT statement used to build test cases.

    In the initial case, all columns are selected from both from_source and joined_source. Test cases will generally
    change the selected columns to see if the sources are pruned appropriately.

    -- test0
    SELECT
      from_source.col0 AS from_source_col0
      , from_source.col1 AS from_source_col1
      , from_source.join_col AS from_source_join_col
      , joined_source.col0 AS joined_source_col0
      , joined_source.col1 AS joined_source_col1
      , joined_source.join_col AS joined_source_join_col
    FROM (
      -- from_source
      SELECT
        from_source_table.col0 AS col0
        , from_source_table.col1 AS col1
        , from_source_table.join_col AS join_col
      FROM demo.from_source_table from_source_table
    ) from_source
    JOIN (
      -- joined_source
      SELECT
        joined_source_table.col0 AS col0
        , joined_source_table.col1 AS col1
        , joined_source_table.join_col AS join_col
      FROM demo.joined_source_table joined_source_table
    ) joined_source
    ON
      from_source.join_col = joined_source.join_col
    """
    return SqlSelectStatementNode.create(
        description="test0",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="from_source", column_name="col0")
                ),
                column_alias="from_source_col0",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="from_source", column_name="col1")
                ),
                column_alias="from_source_col1",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="from_source", column_name="join_col")
                ),
                column_alias="from_source_join_col",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="joined_source", column_name="col0")
                ),
                column_alias="joined_source_col0",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="joined_source", column_name="col1")
                ),
                column_alias="joined_source_col1",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="joined_source", column_name="join_col")
                ),
                column_alias="joined_source_join_col",
            ),
        ),
        from_source=SqlSelectStatementNode.create(
            description="from_source",
            select_columns=(
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(
                            table_alias="from_source_table",
                            column_name="col0",
                        )
                    ),
                    column_alias="col0",
                ),
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(
                            table_alias="from_source_table",
                            column_name="col1",
                        )
                    ),
                    column_alias="col1",
                ),
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(
                            table_alias="from_source_table",
                            column_name="join_col",
                        )
                    ),
                    column_alias="join_col",
                ),
            ),
            from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="from_source_table")),
            from_source_alias="from_source_table",
        ),
        from_source_alias="from_source",
        join_descs=(
            SqlJoinDescription(
                right_source=SqlSelectStatementNode.create(
                    description="joined_source",
                    select_columns=(
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(
                                    table_alias="joined_source_table",
                                    column_name="col0",
                                )
                            ),
                            column_alias="col0",
                        ),
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(
                                    table_alias="joined_source_table",
                                    column_name="col1",
                                )
                            ),
                            column_alias="col1",
                        ),
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(
                                    table_alias="joined_source_table",
                                    column_name="join_col",
                                )
                            ),
                            column_alias="join_col",
                        ),
                    ),
                    from_source=SqlTableNode.create(
                        sql_table=SqlTable(schema_name="demo", table_name="joined_source_table")
                    ),
                    from_source_alias="joined_source_table",
                ),
                right_source_alias="joined_source",
                on_condition=SqlComparisonExpression.create(
                    left_expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="from_source", column_name="join_col")
                    ),
                    comparison=SqlComparison.EQUALS,
                    right_expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="joined_source", column_name="join_col")
                    ),
                ),
                join_type=SqlJoinType.INNER,
            ),
        ),
    )


def test_no_pruning(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    column_pruner: SqlColumnPrunerOptimizer,
    base_select_statement: SqlSelectStatementNode,
) -> None:
    """Tests a case where no pruning should occur."""
    logger.debug(LazyFormat("Pruning select statement", base_select_statement=base_select_statement.structure_text()))

    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=base_select_statement,
        plan_id="before_pruning",
    )
    column_pruned_select_node = column_pruner.optimize(base_select_statement)
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=column_pruned_select_node,
        plan_id="after_pruning",
    )


def test_prune_from_source(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    column_pruner: SqlColumnPrunerOptimizer,
    base_select_statement: SqlSelectStatementNode,
) -> None:
    """Tests a case where columns should be pruned from the FROM clause."""
    select_statement_with_some_from_source_column_removed = SqlSelectStatementNode.create(
        description="test0",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="from_source", column_name="col0")
                ),
                column_alias="from_source_col0",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="joined_source", column_name="col0")
                ),
                column_alias="joined_source_col0",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="joined_source", column_name="col1")
                ),
                column_alias="joined_source_col1",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="joined_source", column_name="join_col")
                ),
                column_alias="joined_source_join_col",
            ),
        ),
        from_source=base_select_statement.from_source,
        from_source_alias=base_select_statement.from_source_alias,
        join_descs=base_select_statement.join_descs,
        group_bys=base_select_statement.group_bys,
        order_bys=base_select_statement.order_bys,
        where=base_select_statement.where,
    )

    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=select_statement_with_some_from_source_column_removed,
        plan_id="before_pruning",
    )

    column_pruned_select_node = column_pruner.optimize(select_statement_with_some_from_source_column_removed)
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=column_pruned_select_node,
        plan_id="after_pruning",
    )


def test_prune_joined_source(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    column_pruner: SqlColumnPrunerOptimizer,
    base_select_statement: SqlSelectStatementNode,
) -> None:
    """Tests a case where columns should be pruned from the JOIN clause."""
    select_statement_with_some_joined_source_column_removed = SqlSelectStatementNode.create(
        description="test0",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="from_source", column_name="col0")
                ),
                column_alias="from_source_col0",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="from_source", column_name="col1")
                ),
                column_alias="from_source_col1",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="from_source", column_name="join_col")
                ),
                column_alias="from_source_join_col",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="joined_source", column_name="col0")
                ),
                column_alias="joined_source_col0",
            ),
        ),
        from_source=base_select_statement.from_source,
        from_source_alias=base_select_statement.from_source_alias,
        join_descs=base_select_statement.join_descs,
        group_bys=base_select_statement.group_bys,
        order_bys=base_select_statement.order_bys,
        where=base_select_statement.where,
    )

    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=select_statement_with_some_joined_source_column_removed,
        plan_id="before_pruning",
    )

    column_pruned_select_node = column_pruner.optimize(select_statement_with_some_joined_source_column_removed)
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=column_pruned_select_node,
        plan_id="after_pruning",
    )


def test_dont_prune_if_in_where(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    column_pruner: SqlColumnPrunerOptimizer,
    base_select_statement: SqlSelectStatementNode,
) -> None:
    """Tests that columns aren't pruned from parent sources if columns are used in a where."""
    select_statement_with_other_exprs = SqlSelectStatementNode.create(
        description="test0",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="from_source", column_name="col0")
                ),
                column_alias="from_source_col0",
            ),
        ),
        from_source=base_select_statement.from_source,
        from_source_alias=base_select_statement.from_source_alias,
        join_descs=base_select_statement.join_descs,
        where=SqlIsNullExpression.create(
            SqlColumnReferenceExpression.create(
                col_ref=SqlColumnReference(table_alias="from_source", column_name="col1")
            )
        ),
        group_bys=base_select_statement.group_bys,
        order_bys=base_select_statement.order_bys,
    )

    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=select_statement_with_other_exprs,
        plan_id="before_pruning",
    )

    column_pruned_select_node = column_pruner.optimize(select_statement_with_other_exprs)
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=column_pruned_select_node,
        plan_id="after_pruning",
    )


def test_dont_prune_with_str_expr(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    column_pruner: SqlColumnPrunerOptimizer,
    base_select_statement: SqlSelectStatementNode,
) -> None:
    """Tests that columns aren't pruned from parent sources if there's a string expression in the select."""
    select_statement_with_other_exprs = SqlSelectStatementNode.create(
        description="test0",
        select_columns=(
            SqlSelectColumn(
                expr=SqlStringExpression.create("from_source.col0", requires_parenthesis=False),
                column_alias="some_string_expr",
            ),
        ),
        from_source=base_select_statement.from_source,
        from_source_alias=base_select_statement.from_source_alias,
        join_descs=base_select_statement.join_descs,
        where=base_select_statement.where,
        group_bys=base_select_statement.group_bys,
        order_bys=base_select_statement.order_bys,
    )

    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=select_statement_with_other_exprs,
        plan_id="before_pruning",
    )

    column_pruned_select_node = column_pruner.optimize(select_statement_with_other_exprs)
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=column_pruned_select_node,
        plan_id="after_pruning",
    )


def test_prune_with_str_expr(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    column_pruner: SqlColumnPrunerOptimizer,
    base_select_statement: SqlSelectStatementNode,
) -> None:
    """Tests that columns are from parent sources if there's a string expression in the select with known cols."""
    select_statement_with_other_exprs = SqlSelectStatementNode.create(
        description="test0",
        select_columns=(
            SqlSelectColumn(
                expr=SqlStringExpression.create("from_source.col0", requires_parenthesis=False, used_columns=("col0",)),
                column_alias="some_string_expr",
            ),
        ),
        from_source=base_select_statement.from_source,
        from_source_alias=base_select_statement.from_source_alias,
        join_descs=base_select_statement.join_descs,
        where=base_select_statement.where,
        group_bys=base_select_statement.group_bys,
        order_bys=base_select_statement.order_bys,
    )

    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=select_statement_with_other_exprs,
        plan_id="before_pruning",
    )

    column_pruned_select_node = column_pruner.optimize(select_statement_with_other_exprs)
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=column_pruned_select_node,
        plan_id="after_pruning",
    )


@pytest.fixture
def string_select_statement() -> SqlSelectStatementNode:
    """Test case for propagating a column used in a string expression.

    -- test0
    SELECT
      col0 AS from_source_col0
    FROM (
      -- from_source
      SELECT
        from_source_table.col0 AS col0
        , from_source_table.col1 AS col1
        , from_source_table.join_col AS join_col
      FROM demo.from_source_table from_source_table
    ) from_source
    JOIN (
      -- joined_source
      SELECT
        joined_source_table.col2 AS col2
        , joined_source_table.col3 AS col3
        , joined_source_table.join_col AS join_col
      FROM demo.joined_source_table joined_source_table
    ) joined_source
    ON
      from_source.join_col = joined_source.join_col
    """
    return SqlSelectStatementNode.create(
        description="test0",
        select_columns=(
            SqlSelectColumn(
                expr=SqlStringExpression.create(sql_expr="col0", used_columns=("col0",)),
                column_alias="from_source_col0",
            ),
        ),
        from_source=SqlSelectStatementNode.create(
            description="from_source",
            select_columns=(
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(
                            table_alias="from_source_table",
                            column_name="col0",
                        )
                    ),
                    column_alias="col0",
                ),
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(
                            table_alias="from_source_table",
                            column_name="col1",
                        )
                    ),
                    column_alias="col1",
                ),
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(
                            table_alias="from_source_table",
                            column_name="join_col",
                        )
                    ),
                    column_alias="join_col",
                ),
            ),
            from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="from_source_table")),
            from_source_alias="from_source_table",
        ),
        from_source_alias="from_source",
        join_descs=(
            SqlJoinDescription(
                right_source=SqlSelectStatementNode.create(
                    description="joined_source",
                    select_columns=(
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(
                                    table_alias="joined_source_table",
                                    column_name="col2",
                                )
                            ),
                            column_alias="col0",
                        ),
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(
                                    table_alias="joined_source_table",
                                    column_name="col3",
                                )
                            ),
                            column_alias="col1",
                        ),
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(
                                    table_alias="joined_source_table",
                                    column_name="join_col",
                                )
                            ),
                            column_alias="join_col",
                        ),
                    ),
                    from_source=SqlTableNode.create(
                        sql_table=SqlTable(schema_name="demo", table_name="joined_source_table")
                    ),
                    from_source_alias="joined_source_table",
                ),
                right_source_alias="joined_source",
                on_condition=SqlComparisonExpression.create(
                    left_expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="from_source", column_name="join_col")
                    ),
                    comparison=SqlComparison.EQUALS,
                    right_expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="joined_source", column_name="join_col")
                    ),
                ),
                join_type=SqlJoinType.INNER,
            ),
        ),
    )


def test_prune_str_expr(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    column_pruner: SqlColumnPrunerOptimizer,
    string_select_statement: SqlSelectStatementNode,
) -> None:
    """Tests a case where a string expr in a node results in the parent being pruned properly."""
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=string_select_statement,
        plan_id="before_pruning",
    )

    column_pruned_select_node = column_pruner.optimize(string_select_statement)
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=column_pruned_select_node,
        plan_id="after_pruning",
    )


@pytest.fixture
def grandparent_pruning_select_statement() -> SqlSelectStatementNode:
    """Test case testing pruning of grandparents in a select statement.

    The string expression for col0 does not have "used_columns" set, so the pruning path is different from the previous
    case.

    -- src2
    SELECT
      col0 AS col0
    FROM (
      -- src1
      SELECT
        src1.col0 AS col0
        , src1.col1 AS col1
      FROM (
        -- from_source1
        SELECT
          src0.col0 AS col0
          , src0.col1 AS col1
          , src0.col2 AS col2
        FROM demo.src0 src0
      ) src1
    ) src2
    """
    return SqlSelectStatementNode.create(
        description="src2",
        select_columns=(
            SqlSelectColumn(
                expr=SqlStringExpression.create(sql_expr="col0"),
                column_alias="col0",
            ),
        ),
        from_source=SqlSelectStatementNode.create(
            description="src1",
            select_columns=(
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(
                            table_alias="src1",
                            column_name="col0",
                        )
                    ),
                    column_alias="col0",
                ),
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(
                            table_alias="src1",
                            column_name="col1",
                        )
                    ),
                    column_alias="col1",
                ),
            ),
            from_source=SqlSelectStatementNode.create(
                description="src0",
                select_columns=(
                    SqlSelectColumn(
                        expr=SqlColumnReferenceExpression.create(
                            col_ref=SqlColumnReference(
                                table_alias="src0",
                                column_name="col0",
                            )
                        ),
                        column_alias="col0",
                    ),
                    SqlSelectColumn(
                        expr=SqlColumnReferenceExpression.create(
                            col_ref=SqlColumnReference(
                                table_alias="src0",
                                column_name="col1",
                            )
                        ),
                        column_alias="col1",
                    ),
                    SqlSelectColumn(
                        expr=SqlColumnReferenceExpression.create(
                            col_ref=SqlColumnReference(
                                table_alias="src0",
                                column_name="col2",
                            )
                        ),
                        column_alias="col2",
                    ),
                ),
                from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="src0")),
                from_source_alias="src0",
            ),
            from_source_alias="src1",
        ),
        from_source_alias="src2",
    )


def test_prune_grandparents(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    column_pruner: SqlColumnPrunerOptimizer,
    grandparent_pruning_select_statement: SqlPlanNode,
) -> None:
    """Tests a case where a string expr in a node prevents the parent from being pruned, but prunes grandparents."""
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=grandparent_pruning_select_statement,
        plan_id="before_pruning",
    )

    column_pruned_select_node = column_pruner.optimize(grandparent_pruning_select_statement)
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=column_pruned_select_node,
        plan_id="after_pruning",
    )


@pytest.fixture
def join_grandparent_pruning_select_statement() -> SqlSelectStatementNode:
    """SELECT statement used to build test cases.

    In the initial case, all columns are selected from both from_source and joined_source. Test cases will generally
    change the selected columns to see if the sources are pruned appropriately.

    -- src4
    SELECT
      col0 AS col0
    FROM src3
    JOIN (
      -- joined_source
      SELECT
        src1.col0 AS col0
        sc1.join_col AS join_col
      FROM (
        SELECT
          src0.col0 AS col0
          , src0.col1 AS col1
          , src0.join_col AS join_col
        FROM src0
      ) src1
    ) src4
    ON
      src3.join_col = src4.join_col
    """
    return SqlSelectStatementNode.create(
        description="4",
        select_columns=(
            SqlSelectColumn(
                expr=SqlStringExpression.create(sql_expr="col0"),
                column_alias="col0",
            ),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="from_source_table")),
        from_source_alias="src3",
        join_descs=(
            SqlJoinDescription(
                right_source=SqlSelectStatementNode.create(
                    description="src1",
                    select_columns=(
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(
                                    table_alias="src1",
                                    column_name="col0",
                                )
                            ),
                            column_alias="col0",
                        ),
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(
                                    table_alias="src1",
                                    column_name="join_col",
                                )
                            ),
                            column_alias="join_col",
                        ),
                    ),
                    from_source=SqlSelectStatementNode.create(
                        description="src0",
                        select_columns=(
                            SqlSelectColumn(
                                expr=SqlColumnReferenceExpression.create(
                                    col_ref=SqlColumnReference(
                                        table_alias="src0",
                                        column_name="col0",
                                    )
                                ),
                                column_alias="col0",
                            ),
                            SqlSelectColumn(
                                expr=SqlColumnReferenceExpression.create(
                                    col_ref=SqlColumnReference(
                                        table_alias="src0",
                                        column_name="col1",
                                    )
                                ),
                                column_alias="col1",
                            ),
                            SqlSelectColumn(
                                expr=SqlColumnReferenceExpression.create(
                                    col_ref=SqlColumnReference(
                                        table_alias="src0",
                                        column_name="join_col",
                                    )
                                ),
                                column_alias="join_col",
                            ),
                        ),
                        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="src0")),
                        from_source_alias="src0",
                    ),
                    from_source_alias="src1",
                ),
                right_source_alias="src4",
                on_condition=SqlComparisonExpression.create(
                    left_expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="src3", column_name="join_col")
                    ),
                    comparison=SqlComparison.EQUALS,
                    right_expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="src4", column_name="join_col")
                    ),
                ),
                join_type=SqlJoinType.INNER,
            ),
        ),
    )


def test_prune_grandparents_in_join_query(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    column_pruner: SqlColumnPrunerOptimizer,
    join_grandparent_pruning_select_statement: SqlSelectStatementNode,
) -> None:
    """Tests pruning grandparents of a join query."""
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=join_grandparent_pruning_select_statement,
        plan_id="before_pruning",
    )

    column_pruned_select_node = column_pruner.optimize(join_grandparent_pruning_select_statement)
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=column_pruned_select_node,
        plan_id="after_pruning",
    )


def test_prune_distinct_select(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    column_pruner: SqlColumnPrunerOptimizer,
) -> None:
    """Test that distinct select node shouldn't be pruned."""
    select_node = SqlSelectStatementNode.create(
        description="test0",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="b", column_name="booking_value")
                ),
                column_alias="booking_value",
            ),
        ),
        from_source=SqlSelectStatementNode.create(
            description="test1",
            select_columns=(
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="a", column_name="booking_value")
                    ),
                    column_alias="booking_value",
                ),
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="a", column_name="bookings")
                    ),
                    column_alias="bookings",
                ),
            ),
            from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="fct_bookings")),
            from_source_alias="a",
            distinct=True,
        ),
        from_source_alias="b",
    )

    logger.debug(LazyFormat("Pruning select statement", select_statement=select_node.structure_text()))

    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=select_node,
        plan_id="before_pruning",
    )

    pruned = column_pruner.optimize(select_node)
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=pruned,
        plan_id="after_pruning",
    )


def test_prune_cross_join_with_unreferenced_side(
    column_pruner: SqlColumnPrunerOptimizer,
    sql_plan_renderer: SqlPlanRenderer,
) -> None:
    """Tests that a CROSS JOIN with an unreferenced subquery retains a valid single column instead of failing."""
    left_source = SqlSelectStatementNode.create(
        description="left_source",
        select_columns=(
            SqlSelectColumn.from_column_reference(table_alias="t1", column_name="a0"),
            SqlSelectColumn.from_column_reference(table_alias="t1", column_name="a1"),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="t1")),
        from_source_alias="t1",
    )
    right_source = SqlSelectStatementNode.create(
        description="right_source",
        select_columns=(
            SqlSelectColumn.from_column_reference(table_alias="t2", column_name="b0"),
            SqlSelectColumn.from_column_reference(table_alias="t2", column_name="b1"),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="t2")),
        from_source_alias="t2",
    )
    select_node = SqlSelectStatementNode.create(
        description="cross_join",
        select_columns=(SqlSelectColumn.from_column_reference(table_alias="r", column_name="b0"),),
        from_source=left_source,
        from_source_alias="l",
        join_descs=(
            SqlJoinDescription(
                right_source=right_source,
                right_source_alias="r",
                join_type=SqlJoinType.CROSS_JOIN,
            ),
        ),
    )

    pruned = column_pruner.optimize(select_node)
    pruned_select = pruned.as_select_node
    assert pruned_select is not None
    pruned_left = pruned_select.from_source.as_select_node
    assert pruned_left is not None
    assert [col.column_alias for col in pruned_left.select_columns] == ["a0"]
    pruned_right = pruned_select.join_descs[0].right_source.as_select_node
    assert pruned_right is not None
    assert [col.column_alias for col in pruned_right.select_columns] == ["b0"]
    assert sql_plan_renderer.render_sql_plan(SqlPlan(pruned)).sql


def test_prune_ungrouped_aggregate_preserves_cardinality(
    column_pruner: SqlColumnPrunerOptimizer,
) -> None:
    """Tests that ungrouped aggregate SELECT nodes retain an aggregate column to preserve 1-row cardinality."""
    agg_subquery = SqlSelectStatementNode.create(
        description="ungrouped_agg",
        select_columns=(
            SqlSelectColumn(expr=SqlIntegerExpression.create(1), column_alias="const_col"),
            SqlSelectColumn(
                expr=SqlAggregateFunctionExpression.create(
                    sql_function=SqlFunction.SUM,
                    sql_function_args=(
                        SqlColumnReferenceExpression.from_column_reference(table_alias="t1", column_name="val"),
                    ),
                ),
                column_alias="sum_val",
            ),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="t1")),
        from_source_alias="t1",
    )

    # Case 1: outer SELECT references only the constant column, not the aggregate.
    select_const_only = SqlSelectStatementNode.create(
        description="select_const_only",
        select_columns=(SqlSelectColumn.from_column_reference(table_alias="a", column_name="const_col"),),
        from_source=agg_subquery,
        from_source_alias="a",
    )
    pruned_const_only = column_pruner.optimize(select_const_only).as_select_node
    assert pruned_const_only is not None
    pruned_agg_1 = pruned_const_only.from_source.as_select_node
    assert pruned_agg_1 is not None
    assert [col.column_alias for col in pruned_agg_1.select_columns] == ["const_col", "sum_val"]

    # Case 2: outer SELECT references no columns from the ungrouped aggregate side of a CROSS JOIN.
    right_source = SqlSelectStatementNode.create(
        description="right_source",
        select_columns=(SqlSelectColumn.from_column_reference(table_alias="t2", column_name="b0"),),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="t2")),
        from_source_alias="t2",
    )
    cross_join = SqlSelectStatementNode.create(
        description="cross_join",
        select_columns=(SqlSelectColumn.from_column_reference(table_alias="r", column_name="b0"),),
        from_source=agg_subquery,
        from_source_alias="a",
        join_descs=(
            SqlJoinDescription(
                right_source=right_source,
                right_source_alias="r",
                join_type=SqlJoinType.CROSS_JOIN,
            ),
        ),
    )
    pruned_cross = column_pruner.optimize(cross_join).as_select_node
    assert pruned_cross is not None
    pruned_agg_2 = pruned_cross.from_source.as_select_node
    assert pruned_agg_2 is not None
    assert [col.column_alias for col in pruned_agg_2.select_columns] == ["sum_val"]


def test_prune_constant_select_over_subquery(
    column_pruner: SqlColumnPrunerOptimizer,
) -> None:
    """Tests that a constant SELECT over a subquery retains a single column in the subquery."""
    inner = SqlSelectStatementNode.create(
        description="inner",
        select_columns=(
            SqlSelectColumn.from_column_reference(table_alias="t", column_name="c0"),
            SqlSelectColumn.from_column_reference(table_alias="t", column_name="c1"),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="t")),
        from_source_alias="t",
    )
    outer = SqlSelectStatementNode.create(
        description="outer",
        select_columns=(SqlSelectColumn(expr=SqlStringExpression.create("1", used_columns=()), column_alias="one"),),
        from_source=inner,
        from_source_alias="inner_alias",
    )

    pruned = column_pruner.optimize(outer).as_select_node
    assert pruned is not None
    pruned_inner = pruned.from_source.as_select_node
    assert pruned_inner is not None
    assert [col.column_alias for col in pruned_inner.select_columns] == ["c0"]


def test_prune_unqualified_where_column_with_cross_join(
    column_pruner: SqlColumnPrunerOptimizer,
) -> None:
    """Tests a CROSS JOIN where an unqualified WHERE column only exists on one side."""
    left_source = SqlSelectStatementNode.create(
        description="left_source",
        select_columns=(
            SqlSelectColumn.from_column_reference(table_alias="t1", column_name="col_a"),
            SqlSelectColumn.from_column_reference(table_alias="t1", column_name="col_unused"),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="t1")),
        from_source_alias="t1",
    )
    right_source = SqlSelectStatementNode.create(
        description="right_source",
        select_columns=(
            SqlSelectColumn.from_column_reference(table_alias="t2", column_name="col_b0"),
            SqlSelectColumn.from_column_reference(table_alias="t2", column_name="col_b1"),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="t2")),
        from_source_alias="t2",
    )
    outer = SqlSelectStatementNode.create(
        description="outer",
        select_columns=(SqlSelectColumn.from_column_reference(table_alias="l", column_name="col_a"),),
        from_source=left_source,
        from_source_alias="l",
        join_descs=(
            SqlJoinDescription(
                right_source=right_source,
                right_source_alias="r",
                join_type=SqlJoinType.CROSS_JOIN,
            ),
        ),
        where=SqlStringExpression.create(sql_expr="col_a > 0", used_columns=("col_a",)),
    )

    pruned = column_pruner.optimize(outer).as_select_node
    assert pruned is not None
    pruned_left = pruned.from_source.as_select_node
    assert pruned_left is not None
    assert [col.column_alias for col in pruned_left.select_columns] == ["col_a"]
    pruned_right = pruned.join_descs[0].right_source.as_select_node
    assert pruned_right is not None
    assert [col.column_alias for col in pruned_right.select_columns] == ["col_b0"]


def test_prune_create_table_as_node(
    column_pruner: SqlColumnPrunerOptimizer,
) -> None:
    """Tests that CTAS propagates all top-level required aliases to its parent SELECT (with and without GROUP BY)."""
    inner = SqlSelectStatementNode.create(
        description="inner",
        select_columns=(
            SqlSelectColumn.from_column_reference(table_alias="t", column_name="dim_col"),
            SqlSelectColumn.from_column_reference(table_alias="t", column_name="metric_col"),
            SqlSelectColumn.from_column_reference(table_alias="t", column_name="unused_col"),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="t")),
        from_source_alias="t",
    )
    dim_col = SqlSelectColumn.from_column_reference(table_alias="src", column_name="dim_col")
    metric_col = SqlSelectColumn.from_column_reference(table_alias="src", column_name="metric_col")

    # Without GROUP BY (previously raised RuntimeError: No columns are required in this node).
    ctas_no_group_by = SqlCreateTableAsNode.create(
        sql_table=SqlTable(schema_name="demo", table_name="out_no_group_by"),
        parent_node=SqlSelectStatementNode.create(
            description="outer_no_group_by",
            select_columns=(dim_col, metric_col),
            from_source=inner,
            from_source_alias="src",
        ),
    )
    pruned_ctas_1 = column_pruner.optimize(ctas_no_group_by)
    parent_1 = pruned_ctas_1.parent_nodes[0].as_select_node
    assert parent_1 is not None
    assert [col.column_alias for col in parent_1.select_columns] == ["dim_col", "metric_col"]
    inner_1 = parent_1.from_source.as_select_node
    assert inner_1 is not None
    assert [col.column_alias for col in inner_1.select_columns] == ["dim_col", "metric_col"]

    # With GROUP BY (previously silently dropped metric_col).
    ctas_with_group_by = SqlCreateTableAsNode.create(
        sql_table=SqlTable(schema_name="demo", table_name="out_with_group_by"),
        parent_node=SqlSelectStatementNode.create(
            description="outer_with_group_by",
            select_columns=(
                dim_col,
                SqlSelectColumn(
                    expr=SqlAggregateFunctionExpression.create(
                        sql_function=SqlFunction.SUM, sql_function_args=(metric_col.expr,)
                    ),
                    column_alias=metric_col.column_alias,
                ),
            ),
            from_source=inner,
            from_source_alias="src",
            group_bys=(dim_col,),
        ),
    )
    pruned_ctas_2 = column_pruner.optimize(ctas_with_group_by)
    parent_2 = pruned_ctas_2.parent_nodes[0].as_select_node
    assert parent_2 is not None
    assert [col.column_alias for col in parent_2.select_columns] == ["dim_col", "metric_col"]


@pytest.mark.parametrize("scalar_function", [SqlFunction.COALESCE, SqlFunction.CONCAT])
def test_prune_scalar_function_does_not_mask_aggregate_or_block_pruning(
    scalar_function: SqlFunction,
    column_pruner: SqlColumnPrunerOptimizer,
    sql_plan_renderer: SqlPlanRenderer,
) -> None:
    """Tests that scalar COALESCE/CONCAT neither masks a real aggregate nor blocks pruning on non-aggregate SELECTs."""
    # Case 1: ungrouped SELECT with scalar function before SUM under a constant outer SELECT.
    # Must retain SUM (not just COALESCE/CONCAT) so both populated (3-row) and empty (0-row) inputs still return 1 row.
    inner_with_scalar_and_sum = SqlSelectStatementNode.create(
        description="inner_scalar_sum",
        select_columns=(
            SqlSelectColumn(
                expr=SqlAggregateFunctionExpression.create(
                    sql_function=scalar_function,
                    sql_function_args=(SqlIntegerExpression.create(1), SqlIntegerExpression.create(0)),
                ),
                column_alias="one",
            ),
            SqlSelectColumn(
                expr=SqlAggregateFunctionExpression.create(
                    sql_function=SqlFunction.SUM,
                    sql_function_args=(
                        SqlColumnReferenceExpression.from_column_reference(table_alias="t", column_name="x"),
                    ),
                ),
                column_alias="total",
            ),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="t")),
        from_source_alias="t",
    )
    outer = SqlSelectStatementNode.create(
        description="outer_const",
        select_columns=(SqlSelectColumn(expr=SqlIntegerExpression.create(42), column_alias="answer"),),
        from_source=inner_with_scalar_and_sum,
        from_source_alias="q",
    )

    pruned = column_pruner.optimize(outer)
    pruned_select = pruned.as_select_node
    assert pruned_select is not None
    pruned_inner = pruned_select.from_source.as_select_node
    assert pruned_inner is not None
    assert [col.column_alias for col in pruned_inner.select_columns] == ["total"]

    unpruned_sql = sql_plan_renderer.render_sql_plan(SqlPlan(outer)).sql
    pruned_sql = sql_plan_renderer.render_sql_plan(SqlPlan(pruned)).sql
    conn = duckdb.connect(":memory:")
    try:
        conn.execute("CREATE TABLE t (x INTEGER)")
        # Empty table: ungrouped aggregate returns 1 row.
        assert conn.execute(pruned_sql).fetchall() == conn.execute(unpruned_sql).fetchall() == [(42,)]
        # Populated table (3 rows): ungrouped aggregate still returns 1 row.
        conn.execute("INSERT INTO t VALUES (10), (20), (30)")
        assert conn.execute(pruned_sql).fetchall() == conn.execute(unpruned_sql).fetchall() == [(42,)]
    finally:
        conn.close()

    # Case 2: ungrouped non-aggregate SELECT with unused scalar function column should prune it.
    non_agg_inner = SqlSelectStatementNode.create(
        description="non_agg_inner",
        select_columns=(
            SqlSelectColumn.from_column_reference(table_alias="t", column_name="keep_col"),
            SqlSelectColumn(
                expr=SqlAggregateFunctionExpression.create(
                    sql_function=scalar_function,
                    sql_function_args=(
                        SqlColumnReferenceExpression.from_column_reference(table_alias="t", column_name="drop_col"),
                        SqlIntegerExpression.create(0),
                    ),
                ),
                column_alias="scalar_drop",
            ),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="t")),
        from_source_alias="t",
    )
    non_agg_outer = SqlSelectStatementNode.create(
        description="non_agg_outer",
        select_columns=(SqlSelectColumn.from_column_reference(table_alias="q", column_name="keep_col"),),
        from_source=non_agg_inner,
        from_source_alias="q",
    )
    pruned_non_agg = column_pruner.optimize(non_agg_outer).as_select_node
    assert pruned_non_agg is not None
    pruned_non_agg_inner = pruned_non_agg.from_source.as_select_node
    assert pruned_non_agg_inner is not None
    assert [col.column_alias for col in pruned_non_agg_inner.select_columns] == ["keep_col"]


@pytest.mark.parametrize("wrapper", ["plain", "group", "distinct"])
@pytest.mark.parametrize("string_constant", [False, True])
def test_prune_opaque_string_aggregate_preserves_cardinality(
    wrapper: str,
    string_constant: bool,
    sql_plan_renderer: SqlPlanRenderer,
) -> None:
    """Tests that unreferenced ungrouped SELECTs with opaque SqlStringExpressions preserve cardinality directly and nested."""
    inner = SqlSelectStatementNode.create(
        description="inner_opaque_agg",
        select_columns=(
            SqlSelectColumn(
                expr=SqlStringExpression.create("1", used_columns=())
                if string_constant
                else SqlIntegerExpression.create(1),
                column_alias="one",
            ),
            SqlSelectColumn(expr=SqlStringExpression.create(sql_expr="SUM(t.x)"), column_alias="total"),
            SqlSelectColumn(
                expr=SqlStringExpression.create("CAST(1 AS INT)", is_row_level=True), column_alias="unused"
            ),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="t")),
        from_source_alias="t",
    )
    direct_outer = SqlSelectStatementNode.create(
        description="outer_const_direct",
        select_columns=(SqlSelectColumn(expr=SqlIntegerExpression.create(42), column_alias="answer"),),
        from_source=inner,
        from_source_alias="q",
    )
    # Nested shape: intermediate SELECT references only `q.one`, under an outer constant SELECT.
    key = SqlSelectColumn.from_column_reference(table_alias="q", column_name="one")
    intermediate = SqlSelectStatementNode.create(
        description="intermediate",
        select_columns=(key,),
        group_bys=(key,) if wrapper == "group" else (),
        distinct=wrapper == "distinct",
        from_source=inner,
        from_source_alias="q",
    )
    nested_outer = SqlSelectStatementNode.create(
        description="outer_const_nested",
        select_columns=(SqlSelectColumn(expr=SqlIntegerExpression.create(42), column_alias="answer"),),
        from_source=intermediate,
        from_source_alias="r",
    )

    with duckdb.connect(":memory:") as conn:
        for size in (0, 3):
            conn.execute(f"CREATE OR REPLACE TABLE t AS SELECT range AS x FROM range({size})")
            for outer_plan, expected in ((direct_outer, 42), (nested_outer, 42), (intermediate, 1)):
                original_sql = sql_plan_renderer.render_sql_plan(SqlPlan(outer_plan)).sql
                assert conn.execute(original_sql).fetchall() == [(expected,)]
                optimized: SqlPlanNode = outer_plan
                for optimizer in SqlGenerationOptionSet.options_for_level(
                    SqlOptimizationLevel.O5, use_column_alias_in_group_by=False
                ).optimizers:
                    optimized = optimizer.optimize(optimized)
                    sql = sql_plan_renderer.render_sql_plan(SqlPlan(optimized)).sql
                    assert conn.execute(sql).fetchall() == [(expected,)]
                assert "AS unused" not in sql


def test_root_select_with_no_required_aliases_still_raises() -> None:
    """Tests that empty initial aliases on plain, aggregate, grouped, or CTAS roots still raise RuntimeError."""
    plain_root = SqlSelectStatementNode.create(
        description="plain_root",
        select_columns=(
            SqlSelectColumn.from_column_reference(table_alias="t", column_name="c0"),
            SqlSelectColumn.from_column_reference(table_alias="t", column_name="c1"),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="t")),
        from_source_alias="t",
    )
    agg_root = SqlSelectStatementNode.create(
        description="agg_root",
        select_columns=(
            SqlSelectColumn(expr=SqlIntegerExpression.create(1), column_alias="one"),
            SqlSelectColumn(
                expr=SqlAggregateFunctionExpression.create(
                    sql_function=SqlFunction.SUM,
                    sql_function_args=(
                        SqlColumnReferenceExpression.from_column_reference(table_alias="t", column_name="x"),
                    ),
                ),
                column_alias="total",
            ),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="t")),
        from_source_alias="t",
    )
    dim_col = SqlSelectColumn.from_column_reference(table_alias="t", column_name="c0")
    grouped_root = SqlSelectStatementNode.create(
        description="grouped_root",
        select_columns=(
            dim_col,
            SqlSelectColumn.from_column_reference(table_alias="t", column_name="c1"),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="t")),
        from_source_alias="t",
        group_bys=(dim_col,),
    )
    ctas_agg_root = SqlCreateTableAsNode.create(
        sql_table=SqlTable(schema_name="demo", table_name="out_table"),
        parent_node=agg_root,
    )

    for root_node in (plain_root, agg_root, grouped_root, ctas_agg_root):
        lookup_builder = SqlCteAliasMappingLookupBuilderVisitor()
        root_node.accept(lookup_builder)
        visitor = SqlMapRequiredColumnAliasesVisitor(
            start_node=root_node,
            required_column_aliases_in_start_node=frozenset(),
            cte_alias_mapping_lookup=lookup_builder.cte_alias_mapping_lookup,
        )
        with pytest.raises(RuntimeError, match="No columns are required in this node"):
            root_node.accept(visitor)


def test_column_pruner_visitor_mismatched_aliases_returns_original() -> None:
    """Tests that SqlColumnPrunerVisitor returns the original node rather than emitting a 0-column SELECT."""
    select_node = SqlSelectStatementNode.create(
        description="select_node",
        select_columns=(SqlSelectColumn.from_column_reference(table_alias="t", column_name="actual_col"),),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="t")),
        from_source_alias="t",
    )
    mapping = NodeToColumnAliasMapping()
    mapping.add_alias(node=select_node, column_alias="nonexistent_col")

    pruned = select_node.accept(SqlColumnPrunerVisitor(mapping))
    assert pruned is select_node


def test_prune_nested_aggregate_and_window(column_pruner: SqlColumnPrunerOptimizer) -> None:
    """A window preserves input rows, while a percentile or a SUM inside a scalar produces one."""
    value = SqlColumnReferenceExpression.from_column_reference(table_alias="t", column_name="x")
    window = SqlWindowFunctionExpression.create(sql_function=SqlWindowFunction.AVERAGE, sql_function_args=(value,))
    total = SqlAggregateFunctionExpression.create(sql_function=SqlFunction.SUM, sql_function_args=(value,))
    nested_sum = SqlAggregateFunctionExpression.create(
        sql_function=SqlFunction.COALESCE, sql_function_args=(total, SqlIntegerExpression.create(0))
    )
    percentile = SqlPercentileExpression.create(
        order_by_arg=value,
        percentile_args=SqlPercentileExpressionArgument.create(percentile=0.5, discrete=False, approximate=False),
    )
    assert not nested_sum.is_aggregate_function
    renderer = DuckDbSqlPlanRenderer()
    with duckdb.connect(":memory:") as connection:
        for expr, aggregated in ((window, False), (nested_sum, True), (percentile, True)):
            assert expr.lineage.contains_aggregate_exprs == aggregated
            inner = SqlSelectStatementNode.create(
                description="projection",
                select_columns=(
                    SqlSelectColumn(expr=SqlIntegerExpression.create(1), column_alias="one"),
                    SqlSelectColumn(expr=expr, column_alias="value"),
                ),
                from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="t")),
                from_source_alias="t",
            )
            outer = SqlSelectStatementNode.create(
                description="read only the constant",
                select_columns=(SqlSelectColumn.from_column_reference(table_alias="q", column_name="one"),),
                from_source=inner,
                from_source_alias="q",
            )
            pruned = column_pruner.optimize(outer)
            original_sql = renderer.render_sql_plan(SqlPlan(outer)).sql
            sql = renderer.render_sql_plan(SqlPlan(pruned)).sql
            assert ("AS value" in sql) == aggregated
            optimized: SqlPlanNode = outer
            for optimizer in SqlGenerationOptionSet.options_for_level(
                SqlOptimizationLevel.O5, use_column_alias_in_group_by=False
            ).optimizers:
                optimized = optimizer.optimize(optimized)
            optimized_sql = renderer.render_sql_plan(SqlPlan(optimized)).sql
            for size in (0, 3):
                connection.execute(f"CREATE OR REPLACE TABLE t AS SELECT range AS x FROM range({size})")
                expected = [(1,)] * (1 if aggregated else size)
                assert connection.execute(original_sql).fetchall() == connection.execute(sql).fetchall() == expected
                assert connection.execute(optimized_sql).fetchall() == expected


@pytest.mark.parametrize(
    "sort_expression",
    [
        SqlColumnAliasReferenceExpression.create("sort_key"),
        SqlStringExpression.create("sort_key", used_columns=("sort_key",)),
        SqlStringExpression.create("sort_key"),
    ],
)
def test_prune_preserves_local_order_by_alias(
    sort_expression: SqlExpressionNode,
    column_pruner: SqlColumnPrunerOptimizer,
    sql_plan_renderer: SqlPlanRenderer,
) -> None:
    """A row-only consumer must keep a renamed ORDER BY key even if it is not the first column."""
    source = SqlSelectStatementNode.create(
        description="latest",
        select_columns=(
            SqlSelectColumn.from_column_reference("t", "id"),
            SqlSelectColumn.from_column_reference("t", "created_at").copy_with_new_alias("sort_key"),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="events")),
        from_source_alias="t",
        order_bys=(SqlOrderByDescription(expr=sort_expression, desc=True),),
        limit=1,
    )
    outer = SqlSelectStatementNode.create(
        description="row only",
        select_columns=(SqlSelectColumn(expr=SqlIntegerExpression.create(1), column_alias="one"),),
        from_source=source,
        from_source_alias="q",
    )
    sql = sql_plan_renderer.render_sql_plan(SqlPlan(column_pruner.optimize(outer))).sql
    with duckdb.connect(":memory:") as connection:
        connection.execute("CREATE TABLE events AS SELECT range AS id, range AS created_at FROM range(3)")
        assert connection.execute(sql).fetchall() == [(1,)]
