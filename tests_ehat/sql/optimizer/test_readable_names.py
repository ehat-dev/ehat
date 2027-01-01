from __future__ import annotations

import logging
from collections.abc import Iterator, Mapping, Sequence

import pytest
from ehat_semantics.sql.sql_exprs import (
    SqlAggregateFunctionExpression,
    SqlColumnReferenceExpression,
    SqlComparison,
    SqlComparisonExpression,
    SqlExpressionNode,
    SqlFunction,
    SqlGenerateUuidExpression,
    SqlStringExpression,
)
from ehat_semantics.sql.sql_join_type import SqlJoinType
from ehat_semantics.sql.sql_table import SqlTable

from ehat.engine.ehat_engine import EhatQueryRequest
from ehat.protocols.sql_client import SqlClient
from ehat.sql.optimizer.readable_names import SqlReadableNameOptimizer
from ehat.sql.sql_ctas_node import SqlCreateTableAsNode
from ehat.sql.sql_cte_node import SqlCteNode
from ehat.sql.sql_plan import SqlPlan, SqlPlanNode, SqlSelectColumn
from ehat.sql.sql_select_node import SqlJoinDescription, SqlSelectStatementNode
from ehat.sql.sql_table_node import SqlTableNode
from ehat_semantic_interfaces.naming.keywords import METRIC_TIME_ELEMENT_NAME
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture, SemanticManifestSetup
from tests_ehat.fixtures.setup_fixtures import EhatTestConfiguration

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.duckdb_only

_TABLE_NAME = "eh_test_orders"


@pytest.fixture
def orders_table(
    ehat_test_configuration: EhatTestConfiguration, create_source_tables: bool, sql_client: SqlClient
) -> Iterator[SqlTableNode]:
    """A table with a column that has the same name as the table, so `eh_test_orders.amount` could mean either."""
    table = SqlTable(schema_name=ehat_test_configuration.ehat_source_schema, table_name=_TABLE_NAME)
    sql_client.execute(
        f"CREATE TABLE {table.sql} AS SELECT 1 AS customer, 5 AS amount, {{'amount': 700}} AS {_TABLE_NAME} "
        "UNION ALL SELECT 2, 6, {'amount': 800}"
    )
    yield SqlTableNode.create(table)
    sql_client.execute(f"DROP TABLE {table.sql}")


def _column(table_alias: str, name: str) -> SqlColumnReferenceExpression:
    return SqlColumnReferenceExpression.from_column_reference(table_alias=table_alias, column_name=name)


def _check_rows(sql_client: SqlClient, node: SqlPlanNode, allow_cte: bool, expected: Sequence[Sequence[int]]) -> str:
    """Check the rows of the query after names are replaced, and return the SQL."""
    renamed = SqlReadableNameOptimizer(allow_cte=allow_cte).optimize(node)
    sql = sql_client.sql_plan_renderer.render_sql_plan(SqlPlan(render_node=renamed)).sql
    rows = sorted(tuple(row) for row in sql_client.query(sql).rows)
    if rows != [tuple(row) for row in expected]:
        pytest.fail(f"Expected {expected} but got {rows} from:\n{sql}")
    return sql


def test_table_name_that_is_also_a_column(sql_client: SqlClient, orders_table: SqlTableNode) -> None:
    """Raw SQL that reads a field of a column doesn't read a column of the table with the same name instead."""
    node = SqlSelectStatementNode.create(
        description="",
        select_columns=(SqlSelectColumn(SqlStringExpression.create(f"{_TABLE_NAME}.amount"), column_alias="total"),),
        from_source=orders_table,
        from_source_alias="orders_src_1",
    )
    sql = _check_rows(sql_client, node, allow_cte=True, expected=[(700,), (800,)])
    if f"{_TABLE_NAME} {_TABLE_NAME}_table" not in sql:
        pytest.fail(f"Expected an alias that says it's a table in:\n{sql}")


def test_comments(sql_client: SqlClient, orders_table: SqlTableNode) -> None:
    """Only the comment that says where the columns are defined is left."""
    node = SqlSelectStatementNode.create(
        description="Read Elements From Semantic Model 'orders'\nMetric Time Dimension 'ordered_at'\n"
        "Read From Time Spine 'all_days'\nCombine Aggregated Outputs\nJoin to Time Spine Dataset\n"
        "Join to Custom Granularity Dataset\nWindow Function for Metric Re-aggregation\n"
        "Re-aggregate Metric via Group By\nAdd column with generated UUID\nRemove Duplicate Times",
        select_columns=(SqlSelectColumn(_column("s", "amount"), column_alias="total"),),
        from_source=orders_table,
        from_source_alias="s",
    )
    sql = _check_rows(sql_client, node, allow_cte=True, expected=[(5,), (6,)])
    comments = [line for line in sql.splitlines() if line.startswith("--")]
    if comments != ["-- Read Elements From Semantic Model 'orders'"]:
        pytest.fail(f"Unexpected comments in:\n{sql}")


def test_random_values_stay_in_a_subquery(sql_client: SqlClient, orders_table: SqlTableNode) -> None:
    """A subquery with random values isn't moved to a CTE, as PostgreSQL would store all of its rows."""
    customer = SqlSelectColumn(_column("s", "customer"), column_alias="customer")
    random_id = SqlSelectColumn(SqlGenerateUuidExpression.create(), column_alias="random_id")
    with_random_id, without_random_id = (
        SqlSelectStatementNode.create(
            description="", select_columns=columns, from_source=orders_table, from_source_alias="s"
        )
        for columns in ((customer, random_id), (customer,))
    )
    node = SqlSelectStatementNode.create(
        description="",
        select_columns=(
            SqlSelectColumn(
                SqlAggregateFunctionExpression.create(SqlFunction.COUNT_DISTINCT, (_column("a", "random_id"),)),
                column_alias="ids",
            ),
        ),
        from_source=with_random_id,
        from_source_alias="a",
        join_descs=(
            SqlJoinDescription(
                right_source=without_random_id,
                right_source_alias="b",
                join_type=SqlJoinType.INNER,
                on_condition=SqlComparisonExpression.create(
                    _column("a", "customer"), SqlComparison.EQUALS, _column("b", "customer")
                ),
            ),
        ),
    )
    sql = _check_rows(sql_client, node, allow_cte=True, expected=[(2,)])
    steps, _, final_select = sql.partition("\n)\n")
    if "WITH" not in steps or "UUID()" in steps or "UUID()" not in final_select:
        pytest.fail(f"Expected a CTE only for the subquery without random values:\n{sql}")


@pytest.mark.parametrize("allow_cte", [True, False])
def test_sources_with_the_same_contents(sql_client: SqlClient, orders_table: SqlTableNode, allow_cte: bool) -> None:
    """Two reads of a table and two similar subqueries in a SELECT get different names, also in the ON condition."""

    def join(right_source: SqlPlanNode, alias: str, comparison: SqlComparison) -> SqlJoinDescription:
        return SqlJoinDescription(
            right_source=right_source,
            right_source_alias=alias,
            join_type=SqlJoinType.INNER,
            on_condition=SqlComparisonExpression.create(
                _column("a", "customer"), comparison, _column(alias, "customer")
            ),
        )

    node = SqlSelectStatementNode.create(
        description="",
        select_columns=(
            SqlSelectColumn(_column("a", "customer"), column_alias="customer"),
            SqlSelectColumn(_column("a", "total"), column_alias="sum_total"),
            SqlSelectColumn(_column("b", "total"), column_alias="count_total"),
            SqlSelectColumn(_column("c", "amount"), column_alias="same_customer_amount"),
            SqlSelectColumn(_column("d", "amount"), column_alias="later_customer_amount"),
        ),
        from_source=_total_by_customer(orders_table, SqlFunction.SUM),
        from_source_alias="a",
        join_descs=(
            join(_total_by_customer(orders_table, SqlFunction.COUNT_DISTINCT), "b", SqlComparison.EQUALS),
            join(orders_table, "c", SqlComparison.EQUALS),
            join(orders_table, "d", SqlComparison.LESS_THAN),
        ),
    )
    expected = [(1, 5, 1, 5, 6)]
    sql = _check_rows(sql_client, node, allow_cte=allow_cte, expected=expected)
    if ("WITH total_by_customer AS (" in sql) != allow_cte:
        pytest.fail(f"Expected CTEs only when they're allowed, but {allow_cte=}:\n{sql}")

    # CREATE TABLE has the same query inside.
    result_table = SqlTable(schema_name=orders_table.sql_table.schema_name, table_name="eh_test_order_results")
    create_node = SqlReadableNameOptimizer(allow_cte).optimize(SqlCreateTableAsNode.create(result_table, node))
    sql_client.execute(sql_client.sql_plan_renderer.render_sql_plan(SqlPlan(render_node=create_node)).sql)
    rows = [tuple(row) for row in sql_client.query(f"SELECT * FROM {result_table.sql}").rows]
    sql_client.execute(f"DROP TABLE {result_table.sql}")
    if rows != expected:
        pytest.fail(f"Expected {expected} but the table has {rows}")


def _total_by_customer(orders_table: SqlTableNode, sql_function: SqlFunction) -> SqlSelectStatementNode:
    customer = SqlSelectColumn(_column("s", "customer"), column_alias="customer")
    total: SqlExpressionNode = SqlAggregateFunctionExpression.create(sql_function, (_column("s", "amount"),))
    return SqlSelectStatementNode.create(
        description="",
        select_columns=(customer, SqlSelectColumn(total, column_alias="total")),
        from_source=orders_table,
        from_source_alias="s",
        group_bys=(customer,),
    )


def _select_totals(sources: Sequence[SqlPlanNode], cte_sources: Sequence[SqlCteNode] = ()) -> SqlSelectStatementNode:
    """Join the sources on the customer and select the total of each one."""
    aliases = tuple(f"source_{index}" for index in range(len(sources)))
    return SqlSelectStatementNode.create(
        description="",
        select_columns=(
            SqlSelectColumn(_column(aliases[0], "customer"), column_alias="customer"),
            SqlSelectColumn(_column(aliases[0], "total"), column_alias="total"),
            *(SqlSelectColumn(_column(alias, "total"), column_alias=f"total_{alias}") for alias in aliases[1:]),
        ),
        cte_sources=tuple(cte_sources),
        from_source=sources[0],
        from_source_alias=aliases[0],
        join_descs=tuple(
            SqlJoinDescription(
                right_source=source,
                right_source_alias=alias,
                join_type=SqlJoinType.INNER,
                on_condition=SqlComparisonExpression.create(
                    _column(aliases[0], "customer"), SqlComparison.EQUALS, _column(alias, "customer")
                ),
            )
            for source, alias in zip(sources[1:], aliases[1:])
        ),
    )


@pytest.mark.parametrize("allow_cte", [True, False])
def test_subquery_after_two_reads_of_a_cte(sql_client: SqlClient, orders_table: SqlTableNode, allow_cte: bool) -> None:
    """The second read is called `total_by_customer_2`, so a subquery with the same contents needs another name."""
    cte = SqlCteNode.create(_total_by_customer(orders_table, SqlFunction.SUM), cte_alias="c0")
    read_cte = SqlTableNode.create(SqlTable(schema_name=None, table_name="c0"))
    counts = _total_by_customer(orders_table, SqlFunction.COUNT_DISTINCT)
    _check_rows(
        sql_client,
        _select_totals((read_cte, read_cte, counts), (cte,)),
        allow_cte,
        expected=[(1, 5, 5, 1), (2, 6, 6, 1)],
    )


@pytest.mark.parametrize("allow_cte", [True, False])
def test_cte_in_a_subquery_has_its_own_scope(
    sql_client: SqlClient, orders_table: SqlTableNode, allow_cte: bool
) -> None:
    """A CTE in a subquery can have the same name as one outside of it."""
    sums = SqlCteNode.create(_total_by_customer(orders_table, SqlFunction.SUM), cte_alias="c0")
    counts = SqlCteNode.create(_total_by_customer(orders_table, SqlFunction.COUNT_DISTINCT), cte_alias="c0")
    read_cte = SqlTableNode.create(SqlTable(schema_name=None, table_name="c0"))
    node = _select_totals((_select_totals((read_cte,), (counts,)), read_cte), (sums,))
    _check_rows(sql_client, node, allow_cte, expected=[(1, 1, 5), (2, 1, 6)])


def test_sql_does_not_depend_on_earlier_queries(
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """The SQL for a query is the same each time, as warehouses reuse results only if the text is the same."""
    engine = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST].ehat_engine
    requests = tuple(
        EhatQueryRequest.create(metric_names=metric_names, group_by_names=(METRIC_TIME_ELEMENT_NAME,))
        for metric_names in (("bookings", "views"), ("bookings_growth_2_weeks",), ("trailing_2_months_revenue",))
    )
    first = tuple(engine.explain(request).sql_statement.sql for request in requests)
    second = tuple(engine.explain(request).sql_statement.sql for request in reversed(requests))[::-1]
    for first_sql, second_sql in zip(first, second):
        if first_sql != second_sql:
            pytest.fail(f"The SQL changed from:\n{first_sql}\n\nto:\n{second_sql}")
