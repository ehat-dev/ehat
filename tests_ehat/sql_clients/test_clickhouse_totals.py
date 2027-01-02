"""Totals on ClickHouse for a column that isn't `Nullable`."""

from __future__ import annotations

import logging
from typing import Optional

import pytest
from ehat_semantics.sql.sql_exprs import (
    SqlAggregateFunctionExpression,
    SqlColumnReference,
    SqlColumnReferenceExpression,
    SqlExpressionNode,
    SqlFunction,
    SqlPercentileExpression,
    SqlPercentileExpressionArgument,
    SqlStringExpression,
)
from ehat_semantics.sql.sql_table import SqlTable
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.toolkit.id_helpers import ehat_random_id

from ehat.protocols.sql_client import SqlClient
from ehat.sql.render.clickhouse import ClickHouseSqlPlanRenderer
from ehat.sql.sql_plan import SqlPlan, SqlSelectColumn
from ehat.sql.sql_select_node import SqlSelectStatementNode
from ehat.sql.sql_table_node import SqlTableNode
from tests_ehat.fixtures.sql_clients.ddl_sql_client import SqlClientWithDDLMethods

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.clickhouse_only

_AMOUNT = SqlColumnReferenceExpression.create(SqlColumnReference("payments", "amount"))


@pytest.fixture
def payments_table(ehat_test_configuration: EhatTestConfiguration, sql_client: SqlClientWithDDLMethods) -> SqlTable:
    """10,000 payments with the amounts 1 to 10,000, and a projection that has the totals by day."""
    table = SqlTable(schema_name=ehat_test_configuration.ehat_system_schema, table_name=f"payments_{ehat_random_id()}")
    sql_client.execute(
        f"""
        CREATE TABLE {table.sql} (
          day Date
          , amount Int64
          , PROJECTION totals_by_day (SELECT day, SUM(amount), COUNT(*) GROUP BY day)
        ) ENGINE = MergeTree ORDER BY day
        """
    )
    sql_client.execute(
        f"INSERT INTO {table.sql} SELECT toDate('2026-01-01') + modulo(number, 10), number + 1 FROM numbers(10000)"
    )
    return table


def _aggregate(function: SqlFunction, *args: SqlExpressionNode) -> SqlExpressionNode:
    return SqlAggregateFunctionExpression.create(sql_function=function, sql_function_args=args)


def _render_total(table: SqlTable, expr: SqlExpressionNode, where: Optional[str] = None) -> str:
    """Render `SELECT <expr> AS total FROM <table> WHERE <where>`."""
    node = SqlSelectStatementNode.create(
        description="Total",
        select_columns=(SqlSelectColumn(expr, "total"),),
        from_source=SqlTableNode.create(table),
        from_source_alias="payments",
        where=SqlStringExpression.create(where) if where is not None else None,
    )
    return ClickHouseSqlPlanRenderer().render_sql_plan(SqlPlan(node)).sql


@pytest.mark.parametrize(
    ("expr", "total", "total_over_no_rows"),
    (
        (_aggregate(SqlFunction.SUM, _AMOUNT), 50005000, None),
        (_aggregate(SqlFunction.AVERAGE, _AMOUNT), 5000.5, None),
        (_aggregate(SqlFunction.MIN, _AMOUNT), 1, None),
        (_aggregate(SqlFunction.MAX, _AMOUNT), 10000, None),
        (
            SqlPercentileExpression.create(
                _AMOUNT, SqlPercentileExpressionArgument.create(0.5, discrete=False, approximate=False)
            ),
            5000.5,
            None,
        ),
        (
            _aggregate(SqlFunction.COALESCE, _aggregate(SqlFunction.SUM, _AMOUNT), SqlStringExpression.create("7")),
            50005000,
            7,
        ),
        (_aggregate(SqlFunction.COUNT, _AMOUNT), 10000, 0),
        (_aggregate(SqlFunction.COUNT_DISTINCT, _AMOUNT), 10000, 0),
    ),
    ids=("sum", "average", "min", "max", "median", "sum_with_fill_value", "count", "count_distinct"),
)
def test_total(
    sql_client: SqlClient,
    payments_table: SqlTable,
    expr: SqlExpressionNode,
    total: float,
    total_over_no_rows: Optional[int],
) -> None:
    """Without the check for rows, ClickHouse gives 0 or nan instead of NULL."""
    assert sql_client.query(_render_total(payments_table, expr)).get_cell_value(0, 0) == total
    result = sql_client.query(_render_total(payments_table, expr, where="amount < 0"))
    assert result.row_count == 1
    assert result.get_cell_value(0, 0) == total_over_no_rows


def test_total_reads_projection(sql_client: SqlClient, payments_table: SqlTable) -> None:
    """The check for rows doesn't stop ClickHouse from reading the totals by day instead of every payment."""
    sql = _render_total(payments_table, _aggregate(SqlFunction.SUM, _AMOUNT))
    plan = sql_client.query(f"EXPLAIN {sql}").text_format()
    assert "ReadFromMergeTree (totals_by_day)" in plan, plan
