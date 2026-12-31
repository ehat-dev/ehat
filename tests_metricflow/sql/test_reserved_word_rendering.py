from __future__ import annotations

import logging

import pytest
from metricflow_semantics.sql.reserved_words import mark_name_in_filter
from metricflow_semantics.sql.sql_exprs import (
    SqlColumnAliasReferenceExpression,
    SqlColumnReference,
    SqlColumnReferenceExpression,
    SqlStringExpression,
)

from metricflow.sql.render.athena import AthenaSqlExpressionRenderer
from metricflow.sql.render.big_query import BigQuerySqlExpressionRenderer
from metricflow.sql.render.clickhouse import ClickHouseSqlExpressionRenderer
from metricflow.sql.render.databricks import DatabricksSqlExpressionRenderer
from metricflow.sql.render.duckdb_renderer import DuckDbSqlExpressionRenderer
from metricflow.sql.render.expr_renderer import SqlExpressionRenderer
from metricflow.sql.render.postgres import PostgresSqlExpressionRenderer
from metricflow.sql.render.redshift import RedshiftSqlExpressionRenderer
from metricflow.sql.render.snowflake import SnowflakeSqlExpressionRenderer
from metricflow.sql.render.trino import TrinoSqlExpressionRenderer
from metricflow.sql.render.vertica import VerticaSqlExpressionRenderer

logger = logging.getLogger(__name__)


@pytest.mark.parametrize(
    ("renderer", "quoted_order", "rendered_user"),
    [
        (AthenaSqlExpressionRenderer(), '"order"', "user"),
        (BigQuerySqlExpressionRenderer(), "`order`", "user"),
        (ClickHouseSqlExpressionRenderer(), '"order"', "user"),
        (DatabricksSqlExpressionRenderer(), "`order`", "user"),
        (DuckDbSqlExpressionRenderer(), '"order"', "user"),
        (PostgresSqlExpressionRenderer(), '"order"', '"user"'),
        (RedshiftSqlExpressionRenderer(), '"order"', '"user"'),
        # Snowflake reads `order` as `ORDER`, so that is the name to quote.
        (SnowflakeSqlExpressionRenderer(), '"ORDER"', "user"),
        (TrinoSqlExpressionRenderer(), '"order"', "user"),
        (VerticaSqlExpressionRenderer(), '"order"', '"user"'),
    ],
    ids=lambda value: value.__class__.__name__ if value.__class__ is not str else "",
)
def test_reserved_words(renderer: SqlExpressionRenderer, quoted_order: str, rendered_user: str) -> None:
    """Reserved words get the quotes of the engine in column names and in filters. Other names don't change."""
    for column_name, expected in (
        ("order", quoted_order),
        ("user", rendered_user),
        ("listing", "listing"),
        # In a model, `expr: current_date` means today's date.
        ("current_date", "current_date"),
    ):
        rendered = tuple(
            renderer.render_sql_expr(expression).sql
            for expression in (
                SqlColumnReferenceExpression.create(SqlColumnReference(table_alias="a", column_name=column_name)),
                SqlColumnAliasReferenceExpression.create(column_name),
                # The value is the same word as the column.
                SqlStringExpression.create(
                    f"{mark_name_in_filter(column_name)} = '{column_name}'", used_columns=(column_name,)
                ),
            )
        )
        if rendered != (f"a.{expected}", expected, f"{expected} = '{column_name}'"):
            pytest.fail(f"{column_name=} {rendered=}")


@pytest.mark.parametrize(
    ("filter_template", "expected_sql"),
    [
        # Quotes that a user added, such as `"{{ Entity('order') }}" = 1`.
        ('"{order}" = 1', "`order` = 1"),
        ("`{order}` = 1", "`order` = 1"),
        # The filter `"{{ Entity('order') | upper }}" = 1`.
        ('"{upper_order}" = 1', "`order` = 1"),
        ("LOWER({order}) = 'a'", "LOWER(`order`) = 'a'"),
        # Values don't change, and quotes in them don't matter.
        ("""note = 'an "order"' AND {order} = "order\"""", """note = 'an "order"' AND `order` = "order\""""),
        ("""name = "O'Brien" AND {order} = 'a'""", """name = "O'Brien" AND `order` = 'a'"""),
    ],
)
def test_reserved_word_in_filter(filter_template: str, expected_sql: str) -> None:
    """Only the column gets the quotes of the engine."""
    marked_name = mark_name_in_filter("order")
    sql_in_filter = filter_template.format(order=marked_name, upper_order=marked_name.upper())
    expression = SqlStringExpression.create(sql_in_filter, used_columns=("order",))
    rendered_sql = BigQuerySqlExpressionRenderer().render_sql_expr(expression).sql
    if rendered_sql != expected_sql:
        pytest.fail(f"{rendered_sql=} {expected_sql=}")
