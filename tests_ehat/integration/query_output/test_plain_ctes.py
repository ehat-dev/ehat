"""A CTE that only selects columns of a table is put in place, without changing the rows."""

from __future__ import annotations

import logging

import pytest
from ehat_semantics.sql.sql_exprs import (
    SqlAggregateFunctionExpression,
    SqlColumnReferenceExpression,
    SqlExpressionNode,
    SqlFunction,
    SqlGenerateUuidExpression,
    SqlStringExpression,
    SqlWindowFunction,
    SqlWindowFunctionExpression,
)
from ehat_semantics.sql.sql_join_type import SqlJoinType
from ehat_semantics.sql.sql_table import SqlTable

from ehat.engine.ehat_engine import EhatQueryRequest
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from ehat.sql.optimizer.plain_cte_inliner import SqlPlainCteInliner
from ehat.sql.sql_cte_node import SqlCteNode
from ehat.sql.sql_plan import SqlPlan, SqlPlanNode, SqlSelectColumn
from ehat.sql.sql_select_node import SqlJoinDescription, SqlSelectStatementNode
from ehat.sql.sql_table_node import SqlTableNode
from tests_ehat.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)


def test_rows_of_a_table_are_not_a_step(it_helpers: IntegrationTestHelpers) -> None:
    """The metric and the metric in its filter read the same table, but need other columns of it."""
    results = []
    sql = ""
    for level in (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5):
        result = it_helpers.ehat_engine.query(
            EhatQueryRequest.create(
                metric_names=("booking_value",),
                group_by_names=("booking__is_instant",),
                where_constraints=("{{ Metric('bookings', group_by=['listing']) }} > 2",),
                sql_optimization_level=level,
            )
        )
        if result.result_df is None:
            pytest.fail("Expected a result")
        results.append(sorted(result.result_df.rows, key=str))
        sql = result.sql
    if not results[0] or results[0] != [pytest.approx(row) for row in results[1]]:
        pytest.fail(f"Expected {results[0]}, got {results[1]} from:\n{sql}")
    if "WITH " in sql:
        pytest.fail(f"Expected no CTE in:\n{sql}")


def _cte(
    it_helpers: IntegrationTestHelpers,
    value: SqlExpressionNode,
    where: SqlExpressionNode | None = None,
    limit: int | None = None,
    distinct: bool = False,
    is_grouped: bool = False,
    is_joined: bool = False,
) -> SqlSelectStatementNode:
    """Return a SELECT from the listings."""
    listings = SqlTableNode.create(SqlTable(it_helpers.source_schema, "dim_listings_latest"))
    columns = (SqlSelectColumn(value, "value"),)
    return SqlSelectStatementNode.create(
        description="Listings",
        select_columns=columns,
        from_source=listings,
        from_source_alias="t",
        join_descs=(SqlJoinDescription(listings, "other", SqlJoinType.CROSS_JOIN),) if is_joined else (),
        group_bys=columns if is_grouped else (),
        where=where,
        limit=limit,
        distinct=distinct,
    )


_CAPACITY = SqlColumnReferenceExpression.from_column_reference("t", "capacity")


@pytest.mark.parametrize(
    "case, is_inlined",
    (
        ("column", True),
        ("calculation", True),
        ("where", False),
        ("limit", False),
        ("distinct", False),
        ("group_by", False),
        ("join", False),
        ("total", False),
        ("random", False),
        ("generated_id", False),
        ("window", False),
    ),
)
def test_cte_is_inlined(it_helpers: IntegrationTestHelpers, case: str, is_inlined: bool) -> None:
    """Reads a CTE twice. Each of them returns the same rows, and has the same values, as long as it's stored once."""
    calculation = SqlStringExpression.create("capacity * 2", used_columns=("capacity",))
    random = SqlStringExpression.create("RANDOM()", used_columns=(), is_row_level=True)
    total = SqlAggregateFunctionExpression.create(SqlFunction.SUM, (_CAPACITY,))
    cte = {
        "column": _cte(it_helpers, _CAPACITY),
        "calculation": _cte(it_helpers, calculation),
        "where": _cte(it_helpers, _CAPACITY, where=SqlStringExpression.create("capacity > 2")),
        "limit": _cte(it_helpers, _CAPACITY, limit=1),
        "distinct": _cte(it_helpers, _CAPACITY, distinct=True),
        "group_by": _cte(it_helpers, _CAPACITY, is_grouped=True),
        "join": _cte(it_helpers, _CAPACITY, is_joined=True),
        "total": _cte(it_helpers, total),
        "random": _cte(it_helpers, random),
        "generated_id": _cte(it_helpers, SqlGenerateUuidExpression.create()),
        "window": _cte(it_helpers, SqlWindowFunctionExpression.create(SqlWindowFunction.MAX, (_CAPACITY,))),
    }[case]
    table = SqlTableNode.create(SqlTable(schema_name=None, table_name="listings_cte"))
    # Another CTE that only returns the rows of the first one.
    copy = SqlSelectStatementNode.create(
        description="Copy",
        select_columns=(SqlSelectColumn(SqlColumnReferenceExpression.from_column_reference("src", "value"), "copied"),),
        from_source=table,
        from_source_alias="src",
    )
    node: SqlPlanNode = SqlSelectStatementNode.create(
        description="Join",
        select_columns=(
            SqlSelectColumn(SqlColumnReferenceExpression.from_column_reference("a", "value"), "value"),
            SqlSelectColumn(SqlColumnReferenceExpression.from_column_reference("b", "copied"), "copied"),
        ),
        from_source=table,
        from_source_alias="a",
        join_descs=(SqlJoinDescription(SqlTableNode.create(SqlTable(None, "copy_cte")), "b", SqlJoinType.CROSS_JOIN),),
        cte_sources=(SqlCteNode.create(cte, "listings_cte"), SqlCteNode.create(copy, "copy_cte")),
    )
    render = it_helpers.sql_client.sql_plan_renderer.render_sql_plan
    sql = render(SqlPlan(SqlPlainCteInliner().optimize(node))).sql
    if ("listings_cte AS (" not in sql) is not is_inlined or "copy_cte AS (" in sql:
        pytest.fail(f"Expected {is_inlined=} and no copy in:\n{sql}")
    if case in ("random", "generated_id", "limit"):
        # The rows are different each time.
        return
    expected, actual = (sorted(it_helpers.sql_client.query(x).rows, key=str) for x in (render(SqlPlan(node)).sql, sql))
    if not expected or actual != expected:
        pytest.fail(f"Expected {expected}, got {actual} from:\n{sql}")


@pytest.mark.parametrize("name_in_subquery", ("x", "y"))
def test_subquery_has_cte_with_the_same_name(it_helpers: IntegrationTestHelpers, name_in_subquery: str) -> None:
    """In the subquery, `x` is another CTE than outside of it, and `y` still reads the `x` from outside."""

    def select_from(name: str, *ctes: SqlCteNode) -> SqlSelectStatementNode:
        return SqlSelectStatementNode.create(
            description="Read CTE",
            select_columns=(
                SqlSelectColumn(SqlColumnReferenceExpression.from_column_reference("s", "value"), "value"),
            ),
            from_source=SqlTableNode.create(SqlTable(None, name)),
            from_source_alias="s",
            cte_sources=ctes,
        )

    large = _cte(it_helpers, _CAPACITY, where=SqlStringExpression.create("capacity > 4"))
    small = _cte(it_helpers, _CAPACITY, where=SqlStringExpression.create("capacity < 4"))
    outer_x = _cte(it_helpers, _CAPACITY) if name_in_subquery == "x" else small
    node = SqlSelectStatementNode.create(
        description="Read subquery",
        select_columns=(SqlSelectColumn(SqlColumnReferenceExpression.from_column_reference("sub", "value"), "value"),),
        from_source=select_from(name_in_subquery, SqlCteNode.create(large, "x")),
        from_source_alias="sub",
        cte_sources=(SqlCteNode.create(outer_x, "x"), SqlCteNode.create(select_from("x"), "y")),
    )
    render = it_helpers.sql_client.sql_plan_renderer.render_sql_plan
    sql = render(SqlPlan(SqlPlainCteInliner().optimize(node))).sql
    expected, actual = (it_helpers.sql_client.query(x).rows for x in (render(SqlPlan(node)).sql, sql))
    if not expected or actual != expected:
        pytest.fail(f"Expected {expected}, got {actual} from:\n{sql}")


def test_copies_have_different_columns() -> None:
    """The column pruner needs a separate node for each place, to leave out columns that only another place uses."""
    table = SqlTableNode.create(SqlTable(None, "x"))
    column = SqlSelectColumn(SqlColumnReferenceExpression.from_column_reference("a", "value"), "value")
    rows = SqlSelectStatementNode.create(
        description="Rows",
        select_columns=(column,),
        from_source=SqlTableNode.create(SqlTable("demo", "listings")),
        from_source_alias="a",
    )
    optimized = SqlPlainCteInliner().optimize(
        SqlSelectStatementNode.create(
            description="Join",
            select_columns=(column,),
            from_source=table,
            from_source_alias="a",
            join_descs=(SqlJoinDescription(table, "b", SqlJoinType.CROSS_JOIN),),
            cte_sources=(SqlCteNode.create(rows, "x"),),
        )
    )
    select = optimized.as_select_node
    if select is None or select.from_source is select.join_descs[0].right_source:
        pytest.fail("Expected two nodes")


def test_table_next_to_subquery_with_cte() -> None:
    """Next to a subquery with the CTE `x`, a table `x` is still that table."""
    table = SqlTableNode.create(SqlTable(None, "x"))
    column = SqlSelectColumn(SqlColumnReferenceExpression.from_column_reference("a", "value"), "value")

    def select_from(source: SqlPlanNode, *ctes: SqlCteNode, joins: tuple[SqlJoinDescription, ...] = ()) -> SqlPlanNode:
        return SqlSelectStatementNode.create(
            description="Select",
            select_columns=(column,),
            from_source=source,
            from_source_alias="a",
            cte_sources=ctes,
            join_descs=joins,
        )

    rows = select_from(SqlTableNode.create(SqlTable("demo", "listings")))
    subquery = select_from(table, SqlCteNode.create(rows, "x"))
    optimized = SqlPlainCteInliner().optimize(
        select_from(subquery, joins=(SqlJoinDescription(table, "b", SqlJoinType.CROSS_JOIN),))
    )
    select = optimized.as_select_node
    if select is None or select.from_source.parent_nodes[0] is table:
        pytest.fail("Expected that the subquery reads `demo.listings`")
    if select.join_descs[0].right_source is not table:
        pytest.fail("Expected that the join still reads the table `x`")
