from __future__ import annotations

from typing import cast

import duckdb
import pytest
from _pytest.fixtures import FixtureRequest
from metricflow_semantics.sql.sql_exprs import (
    SqlAggregateFunctionExpression,
    SqlColumnReference,
    SqlColumnReferenceExpression,
    SqlComparison,
    SqlComparisonExpression,
    SqlFunction,
    SqlGenerateUuidExpression,
    SqlIntegerExpression,
    SqlLogicalExpression,
    SqlLogicalOperator,
    SqlStringExpression,
    SqlStringLiteralExpression,
)
from metricflow_semantics.sql.sql_join_type import SqlJoinType
from metricflow_semantics.sql.sql_table import SqlTable
from metricflow_semantics.test_helpers.config_helpers import MetricFlowTestConfiguration

from metricflow.protocols.sql_client import SqlClient, SqlEngine
from metricflow.sql.optimizer.rewriting_sub_query_reducer import SqlRewritingSubQueryReducer
from metricflow.sql.render.duckdb_renderer import DuckDbSqlPlanRenderer
from metricflow.sql.sql_plan import (
    SqlPlan,
    SqlSelectColumn,
)
from metricflow.sql.sql_select_node import SqlJoinDescription, SqlOrderByDescription, SqlSelectStatementNode
from metricflow.sql.sql_table_node import SqlTableNode
from tests_metricflow.sql.compare_sql_plan import assert_default_rendered_sql_equal, assert_rendered_sql_equal


def _base_select_statement(*, apply_limits: bool) -> SqlSelectStatementNode:
    """Build nested filters with optional limits between stages.

    -- src3
    SELECT
      SUM(src2.col0) AS bookings
      src2.col1 AS ds
      -- src2
      SELECT
        src1.bookings AS bookings
        , src1.ds AS ds
      FROM (
        -- src1
        SELECT
          1 AS bookings
          , src0.ds AS ds
        FROM demo.fct_bookings src0
        LIMIT 2
      ) src1
      WHERE src1.ds >= "2020-01-01"
      LIMIT 1
    ) src2
    WHERE src2.ds <= "2020-01-05"
    GROUP BY src2.ds
    ORDER BY src2.ds
    """
    return SqlSelectStatementNode.create(
        description="src3",
        select_columns=(
            SqlSelectColumn(
                expr=SqlAggregateFunctionExpression.create(
                    sql_function=SqlFunction.SUM,
                    sql_function_args=[
                        SqlColumnReferenceExpression.create(
                            col_ref=SqlColumnReference(table_alias="src2", column_name="bookings")
                        )
                    ],
                ),
                column_alias="bookings",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="src2", column_name="ds")
                ),
                column_alias="ds",
            ),
        ),
        from_source=SqlSelectStatementNode.create(
            description="src2",
            select_columns=(
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="src1", column_name="bookings")
                    ),
                    column_alias="bookings",
                ),
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="src1", column_name="ds")
                    ),
                    column_alias="ds",
                ),
            ),
            from_source=SqlSelectStatementNode.create(
                description="src1",
                select_columns=(
                    SqlSelectColumn(
                        expr=SqlColumnReferenceExpression.create(
                            col_ref=SqlColumnReference(
                                table_alias="src0",
                                column_name="bookings",
                            )
                        ),
                        column_alias="bookings",
                    ),
                    SqlSelectColumn(
                        expr=SqlColumnReferenceExpression.create(
                            col_ref=SqlColumnReference(
                                table_alias="src0",
                                column_name="ds",
                            )
                        ),
                        column_alias="ds",
                    ),
                ),
                from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="fct_bookings")),
                from_source_alias="src0",
                limit=2 if apply_limits else None,
            ),
            from_source_alias="src1",
            where=SqlComparisonExpression.create(
                left_expr=SqlColumnReferenceExpression.create(
                    SqlColumnReference(
                        table_alias="src1",
                        column_name="ds",
                    )
                ),
                comparison=SqlComparison.GREATER_THAN_OR_EQUALS,
                right_expr=SqlStringLiteralExpression.create("2020-01-01"),
            ),
            limit=1 if apply_limits else None,
        ),
        from_source_alias="src2",
        group_bys=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    SqlColumnReference(
                        table_alias="src2",
                        column_name="ds",
                    )
                ),
                column_alias="ds",
            ),
        ),
        where=SqlComparisonExpression.create(
            left_expr=SqlColumnReferenceExpression.create(
                SqlColumnReference(
                    table_alias="src2",
                    column_name="ds",
                )
            ),
            comparison=SqlComparison.LESS_THAN_OR_EQUALS,
            right_expr=SqlStringLiteralExpression.create("2020-01-05"),
        ),
        order_bys=(
            SqlOrderByDescription(
                expr=SqlColumnReferenceExpression.create(
                    SqlColumnReference(
                        table_alias="src2",
                        column_name="ds",
                    )
                ),
                desc=False,
            ),
        ),
    )


@pytest.mark.sql_engine_snapshot
def test_reduce_sub_query(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
) -> None:
    """Limits before a filter and an aggregation must stay at their original stages."""
    base_select_statement = _base_select_statement(apply_limits=True)
    assert_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=base_select_statement,
        plan_id="before_reducing",
        sql_client=sql_client,
    )

    sub_query_reducer = SqlRewritingSubQueryReducer(
        has_ambiguous_alias_resolution=sql_client.sql_engine_type is SqlEngine.CLICKHOUSE,
    )

    assert_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=sub_query_reducer.optimize(base_select_statement),
        plan_id="after_reducing",
        sql_client=sql_client,
    )


def test_reduced_where_rewrites_outer_and_nested_predicates() -> None:
    """Nested outer conditions and the inner filter survive source alias rewriting."""
    base_select_statement = _base_select_statement(apply_limits=False)
    outer_where = SqlLogicalExpression.create(
        operator=SqlLogicalOperator.OR,
        args=(
            SqlComparisonExpression.create(
                left_expr=SqlColumnReferenceExpression.create(SqlColumnReference(table_alias="src2", column_name="ds")),
                comparison=SqlComparison.LESS_THAN,
                right_expr=SqlStringLiteralExpression.create("2020-01-03"),
            ),
            SqlComparisonExpression.create(
                left_expr=SqlColumnReferenceExpression.create(SqlColumnReference(table_alias="src2", column_name="ds")),
                comparison=SqlComparison.GREATER_THAN,
                right_expr=SqlStringLiteralExpression.create("2020-01-04"),
            ),
        ),
    )
    outer_node = SqlSelectStatementNode.create(
        description=base_select_statement.description,
        select_columns=base_select_statement.select_columns,
        from_source=base_select_statement.from_source,
        from_source_alias=base_select_statement.from_source_alias,
        group_bys=base_select_statement.group_bys,
        order_bys=base_select_statement.order_bys,
        where=outer_where,
    )
    reduced_node = SqlRewritingSubQueryReducer().optimize(outer_node).as_select_node

    assert reduced_node is not None
    assert reduced_node.where is not None
    assert reduced_node.where.description == "Logical Operator AND"
    assert cast(SqlLogicalExpression, reduced_node.where).args[0].description == "Logical Operator OR"
    references = reduced_node.where.lineage.column_reference_exprs
    assert len(references) == 3
    assert {reference.col_ref.table_alias for reference in references} == {"src0"}
    assert {reference.col_ref.column_name for reference in references} == {"ds"}
    expression_descriptions = {expression.description for expression in reduced_node.where.lineage.other_exprs}
    assert {
        "< Expression",
        "String Literal: 2020-01-03",
        "> Expression",
        "String Literal: 2020-01-04",
        ">= Expression",
        "String Literal: 2020-01-01",
    }.issubset(expression_descriptions)


def _limited_observations(limit: int) -> SqlSelectStatementNode:
    return SqlSelectStatementNode.create(
        description="Limited observations",
        select_columns=(SqlSelectColumn.from_column_reference("t", "id"),),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name="observations")),
        from_source_alias="t",
        limit=limit,
    )


@pytest.mark.parametrize("inner, outer", [(0, 2), (2, 0), (1, 2), (2, 1)])
def test_consecutive_projection_limits(inner: int, outer: int) -> None:
    """Plain projections can collapse into one SELECT with the tighter limit, including zero."""
    query = SqlSelectStatementNode.create(
        description="Project the limited rows",
        select_columns=(SqlSelectColumn.from_column_reference("q", "id"),),
        from_source=_limited_observations(inner),
        from_source_alias="q",
        limit=outer,
    )
    reduced = SqlRewritingSubQueryReducer().optimize(query).as_select_node
    assert reduced is not None
    assert reduced.from_source.as_sql_table_node is not None
    assert reduced.limit == min(inner, outer)


@pytest.mark.parametrize("limit", (0, 1))
def test_limit_before_aggregation(limit: int) -> None:
    """The aggregate consumes the limited input and emits a row even for an empty input."""
    limited = _limited_observations(limit)
    query = SqlSelectStatementNode.create(
        description="Count the limited rows",
        select_columns=(
            SqlSelectColumn(
                expr=SqlAggregateFunctionExpression.create(
                    sql_function=SqlFunction.SUM, sql_function_args=(SqlIntegerExpression.create(1),)
                ),
                column_alias="n",
            ),
        ),
        from_source=limited,
        from_source_alias="q",
    )
    with duckdb.connect() as connection:
        connection.execute("CREATE TABLE observations AS SELECT * FROM range(3) AS data(id)")
        for plan in (query, SqlRewritingSubQueryReducer().optimize(query)):
            sql = DuckDbSqlPlanRenderer().render_sql_plan(SqlPlan(plan)).sql
            assert connection.execute(sql).fetchall() == [(limit if limit else None,)]


def test_zero_limit_on_join_source_is_not_reduced(
    join_select_statement: SqlSelectStatementNode,
) -> None:
    """A zero limit on a joined source must remain attached to that source."""
    right_source = join_select_statement.join_descs[0].right_source.as_select_node
    assert right_source is not None
    zero_limit_source = SqlSelectStatementNode.create(
        description=right_source.description,
        select_columns=right_source.select_columns,
        from_source=right_source.from_source,
        from_source_alias=right_source.from_source_alias,
        limit=0,
    )
    joined_node = SqlSelectStatementNode.create(
        description=join_select_statement.description,
        select_columns=join_select_statement.select_columns,
        from_source=join_select_statement.from_source,
        from_source_alias=join_select_statement.from_source_alias,
        join_descs=(
            SqlJoinDescription(
                right_source=zero_limit_source,
                right_source_alias=join_select_statement.join_descs[0].right_source_alias,
                on_condition=join_select_statement.join_descs[0].on_condition,
                join_type=join_select_statement.join_descs[0].join_type,
            ),
        ),
        group_bys=join_select_statement.group_bys,
        where=join_select_statement.where,
    )

    reduced_node = SqlRewritingSubQueryReducer().optimize(joined_node).as_select_node

    assert reduced_node is not None
    retained_source = reduced_node.join_descs[0].right_source.as_select_node
    assert retained_source is not None
    assert retained_source.limit == 0


@pytest.fixture
def join_select_statement() -> SqlSelectStatementNode:
    """SELECT statement with a join used to build test cases.

    SELECT
      SUM(bookings_src.bookings) AS bookings
      listings_src.country_latest AS listing__country_latest
      bookings_src.ds AS ds
    FROM (
      SELECT
        fct_bookings_src.booking AS bookings
        , 1 AS ds
        , fct_bookings_src.listing_id AS listing
      FROM demo.fct_bookings fct_bookings_src
      WHERE fct_bookings_src.ds >= "2020-01-01"
    ) bookings_src
    JOIN (
      SELECT
        dim_listings_src.country_latest AS country_latest
        , dim_listings_src.listing_id AS listing
      FROM demo.dim_listings dim_listings_src
    ) listings_src
    ON bookings_src.listing = listings_src.listing
    GROUP BY bookings_src.ds
    """
    return SqlSelectStatementNode.create(
        description="query",
        select_columns=(
            SqlSelectColumn(
                expr=SqlAggregateFunctionExpression.create(
                    sql_function=SqlFunction.SUM,
                    sql_function_args=[
                        SqlColumnReferenceExpression.create(
                            col_ref=SqlColumnReference(table_alias="bookings_src", column_name="bookings")
                        )
                    ],
                ),
                column_alias="bookings",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="listings_src", column_name="country_latest")
                ),
                column_alias="listing__country_latest",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="bookings_src", column_name="ds")
                ),
                column_alias="ds",
            ),
        ),
        from_source=SqlSelectStatementNode.create(
            description="bookings_src",
            select_columns=(
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="fct_bookings_src", column_name="booking")
                    ),
                    column_alias="bookings",
                ),
                SqlSelectColumn(
                    expr=SqlStringExpression.create(sql_expr="1", requires_parenthesis=False, used_columns=()),
                    column_alias="ds",
                ),
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="fct_bookings_src", column_name="listing_id")
                    ),
                    column_alias="listing",
                ),
            ),
            from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="fct_bookings")),
            from_source_alias="fct_bookings_src",
        ),
        from_source_alias="bookings_src",
        join_descs=(
            SqlJoinDescription(
                right_source=SqlSelectStatementNode.create(
                    description="listings_src",
                    select_columns=(
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="dim_listings_src", column_name="country")
                            ),
                            column_alias="country_latest",
                        ),
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="dim_listings_src", column_name="listing_id")
                            ),
                            column_alias="listing",
                        ),
                    ),
                    from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="dim_listings")),
                    from_source_alias="dim_listings_src",
                ),
                right_source_alias="listings_src",
                on_condition=SqlComparisonExpression.create(
                    left_expr=SqlColumnReferenceExpression.create(
                        SqlColumnReference(table_alias="bookings_src", column_name="listing"),
                    ),
                    comparison=SqlComparison.EQUALS,
                    right_expr=SqlColumnReferenceExpression.create(
                        SqlColumnReference(table_alias="listings_src", column_name="listing"),
                    ),
                ),
                join_type=SqlJoinType.LEFT_OUTER,
            ),
        ),
        group_bys=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    SqlColumnReference(
                        table_alias="bookings_src",
                        column_name="ds",
                    )
                ),
                column_alias="ds",
            ),
        ),
        where=SqlComparisonExpression.create(
            left_expr=SqlColumnReferenceExpression.create(
                SqlColumnReference(
                    table_alias="bookings_src",
                    column_name="ds",
                )
            ),
            comparison=SqlComparison.LESS_THAN_OR_EQUALS,
            right_expr=SqlStringLiteralExpression.create("2020-01-05"),
        ),
    )


def test_reduce_join(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    join_select_statement: SqlSelectStatementNode,
) -> None:
    """Tests a case where reducing occurs on a JOIN."""
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=join_select_statement,
        plan_id="before_reducing",
    )

    sub_query_reducer = SqlRewritingSubQueryReducer()

    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=sub_query_reducer.optimize(join_select_statement),
        plan_id="after_reducing",
    )


@pytest.fixture
def colliding_select_statement() -> SqlSelectStatementNode:
    """SELECT statement that would cause a collision of table aliases if reduced.

    SELECT
      SUM(bookings_src.bookings) AS bookings
      listings_src.country_latest AS listing__country_latest
      bookings_src.ds AS ds
    FROM (
      SELECT
        colliding_alias.booking AS bookings
        , colliding_alias.ds AS ds
        , colliding_alias.listing_id AS listing
      FROM demo.fct_bookings colliding_alias
      WHERE fct_bookings_src.ds >= "2020-01-01"
    ) bookings_src
    JOIN (
      SELECT
        colliding_alias.country_latest AS country_latest
        , colliding_alias.listing_id AS listing
      FROM demo.dim_listings colliding_alias
    ) listings_src
    ON bookings_src.listing = listings_src.listing
    GROUP BY bookings_src.ds
    """
    return SqlSelectStatementNode.create(
        description="query",
        select_columns=(
            SqlSelectColumn(
                expr=SqlAggregateFunctionExpression.create(
                    sql_function=SqlFunction.SUM,
                    sql_function_args=[
                        SqlColumnReferenceExpression.create(
                            col_ref=SqlColumnReference(table_alias="bookings_src", column_name="bookings")
                        )
                    ],
                ),
                column_alias="bookings",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="listings_src", column_name="listing__country_latest")
                ),
                column_alias="listing__country_latest",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="bookings_src", column_name="ds")
                ),
                column_alias="ds",
            ),
        ),
        from_source=SqlSelectStatementNode.create(
            description="bookings_src",
            select_columns=(
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="colliding_alias", column_name="booking")
                    ),
                    column_alias="bookings",
                ),
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="colliding_alias", column_name="ds")
                    ),
                    column_alias="ds",
                ),
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="colliding_alias", column_name="listing_id")
                    ),
                    column_alias="listing",
                ),
            ),
            from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="fct_bookings")),
            from_source_alias="colliding_alias",
        ),
        from_source_alias="bookings_src",
        join_descs=(
            SqlJoinDescription(
                right_source=SqlSelectStatementNode.create(
                    description="listings_src",
                    select_columns=(
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="colliding_alias", column_name="country")
                            ),
                            column_alias="country_latest",
                        ),
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="colliding_alias", column_name="listing_id")
                            ),
                            column_alias="listing",
                        ),
                    ),
                    from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="dim_listings")),
                    from_source_alias="colliding_alias",
                ),
                right_source_alias="listings_src",
                on_condition=SqlComparisonExpression.create(
                    left_expr=SqlColumnReferenceExpression.create(
                        SqlColumnReference(table_alias="bookings_src", column_name="listing"),
                    ),
                    comparison=SqlComparison.EQUALS,
                    right_expr=SqlColumnReferenceExpression.create(
                        SqlColumnReference(table_alias="listings_src", column_name="listing"),
                    ),
                ),
                join_type=SqlJoinType.LEFT_OUTER,
            ),
        ),
        group_bys=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    SqlColumnReference(
                        table_alias="bookings_src",
                        column_name="ds",
                    )
                ),
                column_alias="ds",
            ),
        ),
        where=SqlComparisonExpression.create(
            left_expr=SqlColumnReferenceExpression.create(
                SqlColumnReference(
                    table_alias="bookings_src",
                    column_name="ds",
                )
            ),
            comparison=SqlComparison.LESS_THAN_OR_EQUALS,
            right_expr=SqlStringLiteralExpression.create("2020-01-05"),
        ),
    )


def test_colliding_alias(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    colliding_select_statement: SqlSelectStatementNode,
) -> None:
    """Tests a case where reducing occurs on a JOIN."""
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=colliding_select_statement,
        plan_id="before_reducing",
    )

    sub_query_reducer = SqlRewritingSubQueryReducer()

    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=sub_query_reducer.optimize(colliding_select_statement),
        plan_id="after_reducing",
    )


@pytest.fixture
def reduce_all_join_select_statement() -> SqlSelectStatementNode:
    """SELECT statement with a join where all sources can be reduced.

    SELECT
      SUM(bookings_src.bookings) AS bookings
      listings_src1.country_latest AS listing__country_latest
      listings_src2.capacity_latest AS listing__capacity_latest
      bookings_src.ds AS ds
    FROM (
      SELECT
        fct_bookings_src.booking AS bookings
        , fct_bookings_src.ds AS ds
        , fct_bookings_src.listing_id AS listing
      FROM demo.fct_bookings fct_bookings_src
      WHERE fct_bookings_src.ds >= "2020-01-01"
    ) bookings_src
    JOIN (
      SELECT
        dim_listings_src1.country_latest AS country_latest
        , dim_listings_src1.listing_id AS listing
      FROM demo.dim_listings dim_listings_src1
    ) listings_src1
    ON bookings_src.listing = listings_src.listing
    JOIN (
      SELECT
        dim_listings_src2.country_latest AS capacity_latest
        , dim_listings_src2.listing_id AS listing
      FROM demo.dim_listings dim_listings_src2
    ) listings_src2
    ON listing_src1.listing = listings_src2.listing
    GROUP BY bookings_src.ds, listings_src1.country_latest, listings_src2.capacity_latest
    """
    return SqlSelectStatementNode.create(
        description="query",
        select_columns=(
            SqlSelectColumn(
                expr=SqlAggregateFunctionExpression.create(
                    sql_function=SqlFunction.SUM,
                    sql_function_args=[
                        SqlColumnReferenceExpression.create(
                            col_ref=SqlColumnReference(table_alias="bookings_src", column_name="bookings")
                        )
                    ],
                ),
                column_alias="bookings",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="listings_src1", column_name="country_latest")
                ),
                column_alias="listing__country_latest",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="listings_src2", column_name="capacity_latest")
                ),
                column_alias="listing__capacity_latest",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="bookings_src", column_name="ds")
                ),
                column_alias="ds",
            ),
        ),
        from_source=SqlSelectStatementNode.create(
            description="bookings_src",
            select_columns=(
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="fct_bookings_src", column_name="booking")
                    ),
                    column_alias="bookings",
                ),
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="fct_bookings_src", column_name="ds")
                    ),
                    column_alias="ds",
                ),
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="fct_bookings_src", column_name="listing_id")
                    ),
                    column_alias="listing",
                ),
            ),
            from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="fct_bookings")),
            from_source_alias="fct_bookings_src",
        ),
        from_source_alias="bookings_src",
        join_descs=(
            SqlJoinDescription(
                right_source=SqlSelectStatementNode.create(
                    description="listings_src1",
                    select_columns=(
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="dim_listings_src1", column_name="country")
                            ),
                            column_alias="country_latest",
                        ),
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="dim_listings_src1", column_name="listing_id")
                            ),
                            column_alias="listing",
                        ),
                    ),
                    from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="dim_listings")),
                    from_source_alias="dim_listings_src1",
                ),
                right_source_alias="listings_src1",
                on_condition=SqlComparisonExpression.create(
                    left_expr=SqlColumnReferenceExpression.create(
                        SqlColumnReference(table_alias="bookings_src", column_name="listing"),
                    ),
                    comparison=SqlComparison.EQUALS,
                    right_expr=SqlColumnReferenceExpression.create(
                        SqlColumnReference(table_alias="listings_src1", column_name="listing"),
                    ),
                ),
                join_type=SqlJoinType.LEFT_OUTER,
            ),
            SqlJoinDescription(
                right_source=SqlSelectStatementNode.create(
                    description="listings_src2",
                    select_columns=(
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="dim_listings_src2", column_name="capacity")
                            ),
                            column_alias="capacity_latest",
                        ),
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="dim_listings_src2", column_name="listing_id")
                            ),
                            column_alias="listing",
                        ),
                    ),
                    from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="dim_listings")),
                    from_source_alias="dim_listings_src2",
                ),
                right_source_alias="listings_src2",
                on_condition=SqlComparisonExpression.create(
                    left_expr=SqlColumnReferenceExpression.create(
                        SqlColumnReference(table_alias="listings_src1", column_name="listing"),
                    ),
                    comparison=SqlComparison.EQUALS,
                    right_expr=SqlColumnReferenceExpression.create(
                        SqlColumnReference(table_alias="listings_src2", column_name="listing"),
                    ),
                ),
                join_type=SqlJoinType.LEFT_OUTER,
            ),
        ),
        group_bys=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    SqlColumnReference(
                        table_alias="bookings_src",
                        column_name="ds",
                    )
                ),
                column_alias="ds",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    SqlColumnReference(
                        table_alias="listings_src1",
                        column_name="country_latest",
                    )
                ),
                column_alias="listing__country_latest",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    SqlColumnReference(
                        table_alias="listings_src2",
                        column_name="capacity_latest",
                    )
                ),
                column_alias="listing__capacity_latest",
            ),
        ),
    )


def test_reduce_all_join_sources(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    reduce_all_join_select_statement: SqlSelectStatementNode,
) -> None:
    """Tests a case where reducing occurs all all sources on a JOIN."""
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=reduce_all_join_select_statement,
        plan_id="before_reducing",
    )

    sub_query_reducer = SqlRewritingSubQueryReducer()

    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=sub_query_reducer.optimize(reduce_all_join_select_statement),
        plan_id="after_reducing",
    )


@pytest.fixture
def reducing_join_statement() -> SqlSelectStatementNode:
    """SELECT statement used to build test cases.

    -- query
    SELECT
      src2.bookings AS bookings
      , src3.listings AS listings
    FROM (
      -- src2
      SELECT
        SUM(src1.bookings) AS bookings
      FROM (
        -- src1
        SELECT
          1 AS bookings
        FROM demo.fct_bookings src0
      ) src1
    ) src2
    CROSS JOIN (
      -- src4
      SELECT
        SUM(src4.listings) AS listings
      FROM demo.fct_listings src4
    ) src3
    """
    return SqlSelectStatementNode.create(
        description="query",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="src2", column_name="bookings")
                ),
                column_alias="bookings",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="src3", column_name="listings")
                ),
                column_alias="listings",
            ),
        ),
        from_source=SqlSelectStatementNode.create(
            description="src2",
            select_columns=(
                SqlSelectColumn(
                    expr=SqlAggregateFunctionExpression.create(
                        sql_function=SqlFunction.SUM,
                        sql_function_args=[
                            SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="src1", column_name="bookings")
                            )
                        ],
                    ),
                    column_alias="bookings",
                ),
            ),
            from_source=SqlSelectStatementNode.create(
                description="src1",
                select_columns=(
                    SqlSelectColumn(
                        expr=SqlStringExpression.create(sql_expr="1", requires_parenthesis=False, used_columns=()),
                        column_alias="bookings",
                    ),
                ),
                from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="fct_bookings")),
                from_source_alias="src0",
            ),
            from_source_alias="src1",
        ),
        from_source_alias="src2",
        join_descs=(
            SqlJoinDescription(
                right_source=SqlSelectStatementNode.create(
                    description="src4",
                    select_columns=(
                        SqlSelectColumn(
                            expr=SqlAggregateFunctionExpression.create(
                                sql_function=SqlFunction.SUM,
                                sql_function_args=[
                                    SqlColumnReferenceExpression.create(
                                        col_ref=SqlColumnReference(table_alias="src4", column_name="listings")
                                    )
                                ],
                            ),
                            column_alias="listings",
                        ),
                    ),
                    from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="fct_listings")),
                    from_source_alias="src4",
                ),
                right_source_alias="src3",
                on_condition=None,
                join_type=SqlJoinType.CROSS_JOIN,
            ),
        ),
    )


def test_reducing_join_statement(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    reducing_join_statement: SqlSelectStatementNode,
) -> None:
    """Tests a case where a join query should not reduce an aggregate."""
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=reducing_join_statement,
        plan_id="before_reducing",
    )

    sub_query_reducer = SqlRewritingSubQueryReducer()

    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=sub_query_reducer.optimize(reducing_join_statement),
        plan_id="after_reducing",
    )


@pytest.fixture
def reducing_join_left_node_statement() -> SqlSelectStatementNode:
    """SELECT statement used to build test cases.

    -- query
    SELECT
      src2.bookings AS bookings
      , src3.listings AS listings
    FROM (
      -- src2
      SELECT
        SUM(src1.bookings) AS bookings
      FROM (
        -- src1
        SELECT
          1 AS bookings
        FROM demo.fct_bookings src0
      ) src1
    ) src2
    CROSS JOIN (
      -- src4
      SELECT
        SUM(src4.listings) AS listings
      FROM demo.fct_listings src4
    ) src3
    """
    return SqlSelectStatementNode.create(
        description="query",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="src2", column_name="bookings")
                ),
                column_alias="bookings",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="src3", column_name="listings")
                ),
                column_alias="listings",
            ),
        ),
        from_source=SqlSelectStatementNode.create(
            description="src4",
            select_columns=(
                SqlSelectColumn(
                    expr=SqlAggregateFunctionExpression.create(
                        sql_function=SqlFunction.SUM,
                        sql_function_args=[
                            SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="src4", column_name="listings")
                            )
                        ],
                    ),
                    column_alias="listings",
                ),
            ),
            from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="fct_listings")),
            from_source_alias="src4",
        ),
        from_source_alias="src2",
        join_descs=(
            SqlJoinDescription(
                right_source=SqlSelectStatementNode.create(
                    description="src2",
                    select_columns=(
                        SqlSelectColumn(
                            expr=SqlAggregateFunctionExpression.create(
                                sql_function=SqlFunction.SUM,
                                sql_function_args=[
                                    SqlColumnReferenceExpression.create(
                                        col_ref=SqlColumnReference(table_alias="src1", column_name="bookings")
                                    )
                                ],
                            ),
                            column_alias="bookings",
                        ),
                    ),
                    from_source=SqlSelectStatementNode.create(
                        description="src1",
                        select_columns=(
                            SqlSelectColumn(
                                expr=SqlStringExpression.create(
                                    sql_expr="1", requires_parenthesis=False, used_columns=()
                                ),
                                column_alias="bookings",
                            ),
                        ),
                        from_source=SqlTableNode.create(
                            sql_table=SqlTable(schema_name="demo", table_name="fct_bookings")
                        ),
                        from_source_alias="src0",
                    ),
                    from_source_alias="src1",
                ),
                right_source_alias="src3",
                on_condition=None,
                join_type=SqlJoinType.CROSS_JOIN,
            ),
        ),
    )


def test_reducing_join_left_node_statement(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    reducing_join_left_node_statement: SqlSelectStatementNode,
) -> None:
    """Tests a case where a join query should not reduced an aggregate."""
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=reducing_join_left_node_statement,
        plan_id="before_reducing",
    )

    sub_query_reducer = SqlRewritingSubQueryReducer()

    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=sub_query_reducer.optimize(reducing_join_left_node_statement),
        plan_id="after_reducing",
    )


def test_rewriting_distinct_select_node_is_not_reduced(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
) -> None:
    """Tests to ensure distinct select node doesn't get overwritten."""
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
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=select_node,
        plan_id="before_reducing",
    )

    sub_query_reducer = SqlRewritingSubQueryReducer()

    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=sub_query_reducer.optimize(select_node),
        plan_id="after_reducing",
    )


def test_sub_query_selecting_a_generated_uuid_is_not_reduced(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
) -> None:
    """A sub-query that materializes a non-deterministic value must not be collapsed.

    GEN_RANDOM_UUID() selected under an alias is evaluated once; substituting the
    expression into the outer query re-evaluates it at every reference site. This is
    the mechanism behind the conversion-metric overcount in issue #2111, where the
    de-duplication window went from partitioning by a materialized mf_internal_uuid
    column to partitioning by a fresh GEN_RANDOM_UUID() per row.
    """
    select_node = SqlSelectStatementNode.create(
        description="outer_query",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="src1", column_name="mf_internal_uuid")
                ),
                column_alias="mf_internal_uuid",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="src1", column_name="visits")
                ),
                column_alias="visits",
            ),
        ),
        from_source=SqlSelectStatementNode.create(
            description="uuid_source",
            select_columns=(
                SqlSelectColumn(
                    expr=SqlGenerateUuidExpression.create(),
                    column_alias="mf_internal_uuid",
                ),
                SqlSelectColumn(
                    expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="src0", column_name="visits")
                    ),
                    column_alias="visits",
                ),
            ),
            from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="fct_visits")),
            from_source_alias="src0",
        ),
        from_source_alias="src1",
    )
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=select_node,
        plan_id="before_reducing",
    )

    sub_query_reducer = SqlRewritingSubQueryReducer()

    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=sub_query_reducer.optimize(select_node),
        plan_id="after_reducing",
    )


def test_joined_sub_query_selecting_a_generated_uuid_is_not_reduced(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
) -> None:
    """The join-reduction path must also leave a non-deterministic sub-query in place.

    The joined source here is otherwise simple enough to reduce, so without the
    determinism check its GEN_RANDOM_UUID() column would be substituted into the
    outer query.
    """
    select_node = SqlSelectStatementNode.create(
        description="outer_query",
        select_columns=(
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="visits_src", column_name="visits")
                ),
                column_alias="visits",
            ),
            SqlSelectColumn(
                expr=SqlColumnReferenceExpression.create(
                    col_ref=SqlColumnReference(table_alias="uuid_src", column_name="mf_internal_uuid")
                ),
                column_alias="mf_internal_uuid",
            ),
        ),
        from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="fct_visits")),
        from_source_alias="visits_src",
        join_descs=(
            SqlJoinDescription(
                right_source=SqlSelectStatementNode.create(
                    description="uuid_source",
                    select_columns=(
                        SqlSelectColumn(
                            expr=SqlGenerateUuidExpression.create(),
                            column_alias="mf_internal_uuid",
                        ),
                        SqlSelectColumn(
                            expr=SqlColumnReferenceExpression.create(
                                col_ref=SqlColumnReference(table_alias="src0", column_name="visit_id")
                            ),
                            column_alias="visit_id",
                        ),
                    ),
                    from_source=SqlTableNode.create(sql_table=SqlTable(schema_name="demo", table_name="fct_buys")),
                    from_source_alias="src0",
                ),
                right_source_alias="uuid_src",
                on_condition=SqlComparisonExpression.create(
                    left_expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="visits_src", column_name="visit_id")
                    ),
                    comparison=SqlComparison.EQUALS,
                    right_expr=SqlColumnReferenceExpression.create(
                        col_ref=SqlColumnReference(table_alias="uuid_src", column_name="visit_id")
                    ),
                ),
                join_type=SqlJoinType.LEFT_OUTER,
            ),
        ),
    )
    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=select_node,
        plan_id="before_reducing",
    )

    sub_query_reducer = SqlRewritingSubQueryReducer()

    assert_default_rendered_sql_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        sql_plan_node=sub_query_reducer.optimize(select_node),
        plan_id="after_reducing",
    )


@pytest.mark.parametrize("use_constant", (True, False))
def test_left_join_preserves_scalar_on_nullable_side(
    join_select_statement: SqlSelectStatementNode,
    use_constant: bool,
) -> None:
    """A missing right row must remain NULL for both constants and COALESCE."""
    join = join_select_statement.join_descs[0]
    right = join.right_source.as_select_node
    assert right is not None and join.join_type == SqlJoinType.LEFT_OUTER
    country, key = right.select_columns
    filled_country = SqlAggregateFunctionExpression.create(
        sql_function=SqlFunction.COALESCE, sql_function_args=(country.expr, SqlStringLiteralExpression.create("other"))
    )
    assert not filled_country.lineage.contains_aggregate_exprs
    country_expr = SqlStringLiteralExpression.create("other") if use_constant else filled_country
    projection = right.with_select_columns((SqlSelectColumn(expr=country_expr, column_alias=country.column_alias), key))
    query = SqlSelectStatementNode.create(
        description="Lookup country",
        select_columns=(SqlSelectColumn.from_column_reference(join.right_source_alias, country.column_alias),),
        from_source=join_select_statement.from_source,
        from_source_alias=join_select_statement.from_source_alias,
        join_descs=(join.with_right_source(projection),),
    )
    reduced = SqlRewritingSubQueryReducer().optimize(query).as_select_node
    assert reduced is not None
    assert reduced.join_descs[0].right_source.as_select_node is not None


def test_distinct_join_sources_preserve_cardinality() -> None:
    """Flattening either input would multiply matching rows or duplicate an unmatched row."""

    def unique_ids(name: str) -> SqlSelectStatementNode:
        return SqlSelectStatementNode.create(
            description="Unique keys",
            select_columns=(SqlSelectColumn.from_column_reference(name, "id"),),
            from_source=SqlTableNode.create(sql_table=SqlTable(schema_name=None, table_name=name)),
            from_source_alias=name,
            distinct=True,
        )

    query = SqlSelectStatementNode.create(
        description="Join distinct sources",
        select_columns=(SqlSelectColumn.from_column_reference("l", "id"),),
        from_source=unique_ids("visitors"),
        from_source_alias="l",
        join_descs=(
            SqlJoinDescription(
                right_source=unique_ids("buyers"),
                right_source_alias="r",
                join_type=SqlJoinType.LEFT_OUTER,
                on_condition=SqlComparisonExpression.create(
                    SqlColumnReferenceExpression.from_column_reference("l", "id"),
                    SqlComparison.EQUALS,
                    SqlColumnReferenceExpression.from_column_reference("r", "id"),
                ),
            ),
        ),
    )
    renderer = DuckDbSqlPlanRenderer()
    with duckdb.connect(":memory:") as connection:
        connection.execute("CREATE TABLE visitors AS SELECT * FROM (VALUES (1), (1), (2), (2)) v(id)")
        connection.execute("CREATE TABLE buyers AS SELECT * FROM (VALUES (1), (1)) b(id)")
        for plan in (query, SqlRewritingSubQueryReducer().optimize(query)):
            sql = renderer.render_sql_plan(SqlPlan(plan)).sql
            assert connection.execute(sql + " ORDER BY ALL").fetchall() == [(1,), (2,)]
