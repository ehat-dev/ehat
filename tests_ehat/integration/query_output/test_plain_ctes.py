"""A CTE that only selects columns of a table is put in place, without changing the rows."""

from __future__ import annotations

import logging

import pytest
from ehat_semantics.sql.sql_exprs import (
    SqlAggregateFunctionExpression,
    SqlColumnReferenceExpression,
    SqlExpressionNode,
    SqlFunction,
    SqlStringExpression,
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
    expected, actual = (sorted(it_helpers.sql_client.query(x).rows, key=str) for x in (render(SqlPlan(node)).sql, sql))
    if not expected or (actual != expected and case not in ("random", "limit")):
        pytest.fail(f"Expected {expected}, got {actual} from:\n{sql}")
