from __future__ import annotations

import logging

from metricflow_semantics.sql.sql_exprs import (
    SqlAggregateFunctionExpression,
    SqlArithmeticExpression,
    SqlArithmeticOperator,
    SqlColumnReference,
    SqlColumnReferenceExpression,
    SqlComparison,
    SqlComparisonExpression,
    SqlFunction,
    SqlIntegerExpression,
    SqlIsNullExpression,
    SqlWindowFunction,
    SqlWindowFunctionExpression,
)
from metricflow_semantics.sql.sql_join_type import SqlJoinType
from metricflow_semantics.sql.sql_table import SqlTable

from metricflow.sql.optimizer.rewriting_sub_query_reducer import SqlRewritingSubQueryReducer
from metricflow.sql.render.expr_renderer import DefaultSqlExpressionRenderer
from metricflow.sql.sql_plan import SqlSelectColumn
from metricflow.sql.sql_select_node import SqlJoinDescription, SqlSelectStatementNode
from metricflow.sql.sql_table_node import SqlTableNode
from metricflow_semantic_interfaces.type_enums import AggregationType

logger = logging.getLogger(__name__)


def _nested_window_expr(table_alias: str = "t") -> SqlArithmeticExpression:
    """Build a non-verbose expression wrapping a window function (`MAX(t.ds) OVER (PARTITION BY t.u) + 1`)."""
    win = SqlWindowFunctionExpression.create(
        sql_function=SqlWindowFunction.MAX,
        sql_function_args=(SqlColumnReferenceExpression.create(SqlColumnReference(table_alias, "ds")),),
        partition_by_args=(SqlColumnReferenceExpression.create(SqlColumnReference(table_alias, "u")),),
    )
    return SqlArithmeticExpression.create(
        left_expr=win,
        operator=SqlArithmeticOperator.ADD,
        right_expr=SqlIntegerExpression.create(1),
    )


def test_is_null_expression_negated_and_window_function_min_max() -> None:
    """Verify `SqlIsNullExpression(negated=...)`, `SqlWindowFunction.MIN`/`MAX`, and window lineage tracking."""
    col_ref = SqlColumnReferenceExpression.create(SqlColumnReference("subq", "user_id"))
    is_null = SqlIsNullExpression.create(col_ref, negated=False)
    is_not_null = SqlIsNullExpression.create(col_ref, negated=True)

    assert not is_null.matches(is_not_null)
    assert is_not_null.matches(SqlIsNullExpression.create(col_ref, negated=True))

    renderer = DefaultSqlExpressionRenderer()
    assert renderer.render_sql_expr(is_null).sql == "subq.user_id IS NULL"
    assert renderer.render_sql_expr(is_not_null).sql == "subq.user_id IS NOT NULL"
    assert renderer.render_sql_expr(is_not_null.rewrite(should_render_table_alias=False)).sql == "user_id IS NOT NULL"

    assert SqlWindowFunction.get_window_function_for_non_additive_agg(AggregationType.MIN) is SqlWindowFunction.MIN
    assert SqlWindowFunction.get_window_function_for_non_additive_agg(AggregationType.MAX) is SqlWindowFunction.MAX
    assert not SqlWindowFunction.MIN.requires_ordering
    assert not SqlWindowFunction.MAX.requires_ordering
    assert SqlWindowFunction.MIN.allows_frame_clause
    assert SqlWindowFunction.MAX.allows_frame_clause

    nested = _nested_window_expr()
    assert nested.as_window_function_expression is None
    assert nested.lineage.contains_window_function_exprs
    assert not col_ref.lineage.contains_window_function_exprs


def test_sub_query_reducer_blocks_reducing_nested_window_functions() -> None:
    """`SqlRewritingSubQueryReducer` must not collapse window functions across WHERE, GROUP BY, JOIN, AGG, DISTINCT, or LIMIT."""
    reducer = SqlRewritingSubQueryReducer()
    base_table = SqlTableNode.create(SqlTable(schema_name="demo", table_name="fct_accounts"))

    # Use a nested window expression (non-verbose) so `is_verbose` does NOT mask missing window guards!
    nested_win_select = SqlSelectStatementNode.create(
        description="nested_window",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("t", "u")),
                column_alias="u",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("t", "ds")),
                column_alias="ds",
            ),
            SqlSelectColumn(expr=_nested_window_expr("t"), column_alias="win_col"),
        ),
        from_source=base_table,
        from_source_alias="t",
    )

    # 1. Parent with nested window + child with WHERE -> must NOT reduce.
    with_where = SqlSelectStatementNode.create(
        description="child_where",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("w", "u")),
                column_alias="u",
            ),
        ),
        from_source=nested_win_select,
        from_source_alias="w",
        where=SqlComparisonExpression.create(
            left_expr=SqlColumnReferenceExpression.create(SqlColumnReference("w", "ds")),
            comparison=SqlComparison.EQUALS,
            right_expr=SqlColumnReferenceExpression.create(SqlColumnReference("w", "win_col")),
        ),
    )
    reduced_where = reducer.optimize(with_where).as_select_node
    assert reduced_where is not None
    assert reduced_where.from_source.as_select_node is not None

    # 2. Parent with nested window + child with GROUP BY (even on non-window column) -> must NOT reduce.
    with_group_by = SqlSelectStatementNode.create(
        description="child_group_by",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("w", "u")),
                column_alias="u",
            ),
            SqlSelectColumn(
                expr=SqlAggregateFunctionExpression.create(
                    sql_function=SqlFunction.SUM,
                    sql_function_args=(SqlColumnReferenceExpression.create(SqlColumnReference("w", "win_col")),),
                ),
                column_alias="sum_win",
            ),
        ),
        from_source=nested_win_select,
        from_source_alias="w",
        group_bys=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("w", "u")),
                column_alias="u",
            ),
        ),
    )
    reduced_gb = reducer.optimize(with_group_by).as_select_node
    assert reduced_gb is not None
    assert reduced_gb.from_source.as_select_node is not None

    # 3. Parent with nested window + child with ungrouped aggregate -> must NOT reduce.
    with_ungrouped_agg = SqlSelectStatementNode.create(
        description="child_ungrouped_agg",
        select_columns=(
            SqlSelectColumn(
                expr=SqlAggregateFunctionExpression.create(
                    sql_function=SqlFunction.SUM,
                    sql_function_args=(SqlColumnReferenceExpression.create(SqlColumnReference("w", "ds")),),
                ),
                column_alias="total_ds",
            ),
        ),
        from_source=nested_win_select,
        from_source_alias="w",
    )
    reduced_agg = reducer.optimize(with_ungrouped_agg).as_select_node
    assert reduced_agg is not None
    assert reduced_agg.from_source.as_select_node is not None

    # 4. Parent with nested window + child with DISTINCT -> must NOT reduce.
    with_distinct = SqlSelectStatementNode.create(
        description="child_distinct",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("w", "win_col")),
                column_alias="win_col",
            ),
        ),
        from_source=nested_win_select,
        from_source_alias="w",
        distinct=True,
    )
    reduced_distinct = reducer.optimize(with_distinct).as_select_node
    assert reduced_distinct is not None
    assert reduced_distinct.from_source.as_select_node is not None

    # 5. `_is_simple_source`: JOIN reading from nested window subquery -> must NOT collapse into JOIN ON.
    right_table = SqlTableNode.create(SqlTable(schema_name="demo", table_name="dim_users"))
    with_join = SqlSelectStatementNode.create(
        description="join_over_window",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("w", "u")),
                column_alias="u",
            ),
        ),
        from_source=nested_win_select,
        from_source_alias="w",
        join_descs=(
            SqlJoinDescription(
                right_source=right_table,
                right_source_alias="r",
                on_condition=SqlComparisonExpression.create(
                    left_expr=SqlColumnReferenceExpression.create(SqlColumnReference("w", "win_col")),
                    comparison=SqlComparison.EQUALS,
                    right_expr=SqlColumnReferenceExpression.create(SqlColumnReference("r", "u")),
                ),
                join_type=SqlJoinType.INNER,
            ),
        ),
    )
    reduced_join = reducer.optimize(with_join).as_select_node
    assert reduced_join is not None
    assert reduced_join.from_source.as_select_node is not None

    # 6. Child with window function reading from parent with LIMIT -> must NOT collapse past LIMIT.
    limited_parent = SqlSelectStatementNode.create(
        description="limited_parent",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("t", "u")),
                column_alias="u",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("t", "ds")),
                column_alias="ds",
            ),
        ),
        from_source=base_table,
        from_source_alias="t",
        limit=10,
    )
    window_over_limit = SqlSelectStatementNode.create(
        description="window_over_limit",
        select_columns=(SqlSelectColumn(expr=_nested_window_expr("lp"), column_alias="win_col"),),
        from_source=limited_parent,
        from_source_alias="lp",
    )
    reduced_limit = reducer.optimize(window_over_limit).as_select_node
    assert reduced_limit is not None
    assert reduced_limit.from_source.as_select_node is not None

    # 7. Child with window function + DISTINCT over simple parent -> must NOT drop DISTINCT.
    distinct_window_over_simple = SqlSelectStatementNode.create(
        description="distinct_window",
        select_columns=(SqlSelectColumn(expr=_nested_window_expr("s"), column_alias="win_col"),),
        from_source=SqlSelectStatementNode.create(
            description="simple_parent",
            select_columns=(
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(SqlColumnReference("t", "u")),
                    column_alias="u",
                ),
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(SqlColumnReference("t", "ds")),
                    column_alias="ds",
                ),
            ),
            from_source=base_table,
            from_source_alias="t",
        ),
        from_source_alias="s",
        distinct=True,
    )
    reduced_distinct_win = reducer.optimize(distinct_window_over_simple).as_select_node
    assert reduced_distinct_win is not None
    assert reduced_distinct_win.distinct

    # 8. Child with window function over ungrouped true-aggregate parent (`SUM(ds)`) -> must NOT collapse.
    ungrouped_agg_parent = SqlSelectStatementNode.create(
        description="ungrouped_agg_parent",
        select_columns=(
            SqlSelectColumn(
                expr=SqlAggregateFunctionExpression.create(
                    sql_function=SqlFunction.SUM,
                    sql_function_args=(SqlColumnReferenceExpression.create(SqlColumnReference("t", "ds")),),
                ),
                column_alias="ds",
            ),
            SqlSelectColumn(
                expr=SqlIntegerExpression.create(1),
                column_alias="u",
            ),
        ),
        from_source=base_table,
        from_source_alias="t",
    )
    window_over_agg = SqlSelectStatementNode.create(
        description="window_over_agg",
        select_columns=(SqlSelectColumn(expr=_nested_window_expr("ap"), column_alias="win_col"),),
        from_source=ungrouped_agg_parent,
        from_source_alias="ap",
    )
    reduced_over_agg = reducer.optimize(window_over_agg).as_select_node
    assert reduced_over_agg is not None
    assert reduced_over_agg.from_source.as_select_node is not None

    # 9. Scalar `COALESCE` in parent (not a true SQL aggregation) STILL reduces cleanly under a window function!
    coalesce_parent = SqlSelectStatementNode.create(
        description="coalesce_parent",
        select_columns=(
            SqlSelectColumn(
                expr=SqlAggregateFunctionExpression.create(
                    sql_function=SqlFunction.COALESCE,
                    sql_function_args=(
                        SqlColumnReferenceExpression.create(SqlColumnReference("t", "ds")),
                        SqlIntegerExpression.create(0),
                    ),
                ),
                column_alias="ds",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("t", "u")),
                column_alias="u",
            ),
        ),
        from_source=base_table,
        from_source_alias="t",
    )
    window_over_coalesce = SqlSelectStatementNode.create(
        description="window_over_coalesce",
        select_columns=(SqlSelectColumn(expr=_nested_window_expr("cp"), column_alias="win_col"),),
        from_source=coalesce_parent,
        from_source_alias="cp",
    )
    reduced_over_coalesce = reducer.optimize(window_over_coalesce).as_select_node
    assert reduced_over_coalesce is not None
    assert reduced_over_coalesce.from_source.as_sql_table_node is not None


def test_table_alias_simplifier_preserves_where_qualification_on_clickhouse_alias_collision() -> None:
    """ClickHouse (`has_ambiguous_alias_resolution=True`) keeps table aliases in `WHERE` when a SELECT alias shadows them."""
    from metricflow_semantics.sql.sql_exprs import SqlLogicalExpression, SqlLogicalOperator

    from metricflow.sql.optimizer.table_alias_simplifier import SqlTableAliasSimplifier
    from metricflow.sql.render.clickhouse import ClickHouseSqlPlanRenderer
    from metricflow.sql.sql_plan import SqlPlan

    inner = SqlSelectStatementNode.create(
        description="window_inner",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("t", "ds__day")),
                column_alias="ds__day",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("t", "account")),
                column_alias="account",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(SqlColumnReference("t", "__account")),
                column_alias="__account",
            ),
            SqlSelectColumn(
                expr=SqlWindowFunctionExpression.create(
                    sql_function=SqlWindowFunction.MAX,
                    sql_function_args=(SqlColumnReferenceExpression.create(SqlColumnReference("t", "ds__day")),),
                    partition_by_args=(SqlColumnReferenceExpression.create(SqlColumnReference("t", "account")),),
                ),
                column_alias="__mf_sa_win",
            ),
        ),
        from_source=SqlTableNode.create(SqlTable(schema_name="demo", table_name="fct_accounts")),
        from_source_alias="t",
    )

    for colliding_alias in ("ds__day", "account"):
        outer = SqlSelectStatementNode.create(
            description="outer_agg",
            select_columns=(
                SqlSelectColumn(
                    expr=SqlAggregateFunctionExpression.create(
                        sql_function=SqlFunction.SUM,
                        sql_function_args=(
                            SqlColumnReferenceExpression.create(SqlColumnReference("subq_0", "__account")),
                        ),
                    ),
                    column_alias=colliding_alias,
                ),
            ),
            from_source=inner,
            from_source_alias="subq_0",
            where=SqlLogicalExpression.create(
                operator=SqlLogicalOperator.AND,
                args=(
                    SqlComparisonExpression.create(
                        left_expr=SqlColumnReferenceExpression.create(SqlColumnReference("subq_0", "ds__day")),
                        comparison=SqlComparison.EQUALS,
                        right_expr=SqlColumnReferenceExpression.create(SqlColumnReference("subq_0", "__mf_sa_win")),
                    ),
                    SqlIsNullExpression.create(
                        arg=SqlColumnReferenceExpression.create(SqlColumnReference("subq_0", "account")),
                        negated=True,
                    ),
                ),
            ),
        )
        simplified = SqlTableAliasSimplifier(has_ambiguous_alias_resolution=True).optimize(outer)
        sql = ClickHouseSqlPlanRenderer().render_sql_plan(SqlPlan(render_node=simplified)).sql
        assert f"subq_0.{colliding_alias}" in sql, sql
