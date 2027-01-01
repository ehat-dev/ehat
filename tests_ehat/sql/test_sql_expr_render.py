from __future__ import annotations

import datetime
import logging
import textwrap
from typing import List

import pytest
from _pytest.fixtures import FixtureRequest
from ehat_semantics.sql.sql_exprs import (
    SqlAddTimeExpression,
    SqlAggregateFunctionExpression,
    SqlArithmeticExpression,
    SqlArithmeticOperator,
    SqlBetweenExpression,
    SqlCaseExpression,
    SqlCastToTimestampExpression,
    SqlColumnReference,
    SqlColumnReferenceExpression,
    SqlColumnReplacements,
    SqlComparison,
    SqlComparisonExpression,
    SqlDateTruncExpression,
    SqlExtractExpression,
    SqlFunction,
    SqlIntegerExpression,
    SqlIsNullExpression,
    SqlLogicalExpression,
    SqlLogicalOperator,
    SqlNullExpression,
    SqlRatioComputationExpression,
    SqlStringExpression,
    SqlStringLiteralExpression,
    SqlWindowFunction,
    SqlWindowFunctionExpression,
    SqlWindowOrderByArgument,
)
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration

from ehat.sql.render.duckdb_renderer import DuckDbSqlExpressionRenderer
from ehat.sql.render.expr_renderer import DefaultSqlExpressionRenderer
from ehat.sql.render.postgres import PostgresSqlExpressionRenderer
from ehat_semantic_interfaces.type_enums.date_part import DatePart
from ehat_semantic_interfaces.type_enums.time_granularity import TimeGranularity
from tests_ehat.snapshot_utils import assert_str_snapshot_equal

logger = logging.getLogger(__name__)


@pytest.fixture
def default_expr_renderer() -> DefaultSqlExpressionRenderer:  # noqa: D103
    return DefaultSqlExpressionRenderer()


def test_str_expr(default_expr_renderer: DefaultSqlExpressionRenderer) -> None:  # noqa: D103
    actual = default_expr_renderer.render_sql_expr(SqlStringExpression.create("a + b")).sql
    expected = "a + b"
    assert actual == expected


def test_col_ref_expr(default_expr_renderer: DefaultSqlExpressionRenderer) -> None:  # noqa: D103
    actual = default_expr_renderer.render_sql_expr(
        SqlColumnReferenceExpression.create(SqlColumnReference("my_table", "my_col"))
    ).sql
    expected = "my_table.my_col"
    assert actual == expected


def test_comparison_expr(default_expr_renderer: DefaultSqlExpressionRenderer) -> None:  # noqa: D103
    actual = default_expr_renderer.render_sql_expr(
        SqlComparisonExpression.create(
            left_expr=SqlColumnReferenceExpression.create(SqlColumnReference("my_table", "my_col")),
            comparison=SqlComparison.EQUALS,
            right_expr=SqlStringExpression.create("a + b"),
        )
    ).sql
    assert actual == "my_table.my_col = (a + b)"


def test_require_parenthesis(default_expr_renderer: DefaultSqlExpressionRenderer) -> None:  # noqa: D103
    actual = default_expr_renderer.render_sql_expr(
        SqlComparisonExpression.create(
            left_expr=SqlColumnReferenceExpression.create(SqlColumnReference("a", "booking_value")),
            comparison=SqlComparison.GREATER_THAN,
            right_expr=SqlStringExpression.create("100", requires_parenthesis=False),
        )
    ).sql

    assert actual == "a.booking_value > 100"


def test_function_expr(default_expr_renderer: DefaultSqlExpressionRenderer) -> None:  # noqa: D103
    actual = default_expr_renderer.render_sql_expr(
        SqlAggregateFunctionExpression.create(
            sql_function=SqlFunction.SUM,
            sql_function_args=[
                SqlColumnReferenceExpression.create(SqlColumnReference("my_table", "a")),
                SqlColumnReferenceExpression.create(SqlColumnReference("my_table", "b")),
            ],
        )
    ).sql
    assert actual == "SUM(my_table.a, my_table.b)"


def test_distinct_agg_expr(default_expr_renderer: DefaultSqlExpressionRenderer) -> None:
    """Distinct aggregation functions require the insertion of the DISTINCT keyword in the rendered function expr."""
    actual = default_expr_renderer.render_sql_expr(
        SqlAggregateFunctionExpression.create(
            sql_function=SqlFunction.COUNT_DISTINCT,
            sql_function_args=[
                SqlColumnReferenceExpression.create(SqlColumnReference("my_table", "a")),
                SqlColumnReferenceExpression.create(SqlColumnReference("my_table", "b")),
            ],
        )
    ).sql

    assert actual == "COUNT(DISTINCT my_table.a, my_table.b)"


def test_nested_function_expr(default_expr_renderer: DefaultSqlExpressionRenderer) -> None:  # noqa: D103
    actual = default_expr_renderer.render_sql_expr(
        SqlAggregateFunctionExpression.create(
            sql_function=SqlFunction.CONCAT,
            sql_function_args=[
                SqlColumnReferenceExpression.create(SqlColumnReference("my_table", "a")),
                SqlAggregateFunctionExpression.create(
                    sql_function=SqlFunction.CONCAT,
                    sql_function_args=[
                        SqlColumnReferenceExpression.create(SqlColumnReference("my_table", "b")),
                        SqlColumnReferenceExpression.create(SqlColumnReference("my_table", "c")),
                    ],
                ),
            ],
        )
    ).sql
    assert actual == "CONCAT(my_table.a, CONCAT(my_table.b, my_table.c))"


def test_null_expr(default_expr_renderer: DefaultSqlExpressionRenderer) -> None:  # noqa: D103
    actual = default_expr_renderer.render_sql_expr(SqlNullExpression.create()).sql
    assert actual == "NULL"


@pytest.mark.parametrize(
    ("operator", "condition", "expected_sql"),
    (
        (SqlLogicalOperator.AND, "1 < 2", "foo AND 1 < 2"),
        (SqlLogicalOperator.AND, "a BETWEEN 1 AND 2", "foo AND a BETWEEN 1 AND 2"),
        (SqlLogicalOperator.AND, "a = 1 or b = 2", "foo AND (a = 1 or b = 2)"),
        (SqlLogicalOperator.AND, "a XOR b", "foo AND (a XOR b)"),
        (SqlLogicalOperator.AND, "a ? b : c", "foo AND (a ? b : c)"),
        (SqlLogicalOperator.AND, "a = 1OR b = 2", "foo AND (a = 1OR b = 2)"),
        (SqlLogicalOperator.AND, "a = 1 AS b", "foo AND (a = 1 AS b)"),
        (SqlLogicalOperator.AND, "a = 1 -- b", "foo\n  AND (\n    a = 1 -- b\n  )"),
        (SqlLogicalOperator.AND, "a = 1 # b", "foo\n  AND (\n    a = 1 # b\n  )"),
        (SqlLogicalOperator.AND, "a = 1 // b", "foo\n  AND (\n    a = 1 // b\n  )"),
        (SqlLogicalOperator.AND, "a = 1\nOR b = 2", "foo\n  AND (\n    a = 1\n    OR b = 2\n  )"),
        (SqlLogicalOperator.OR, "1 < 2", "foo OR 1 < 2"),
        (SqlLogicalOperator.OR, "a = 1 AND b = 2", "foo OR (a = 1 AND b = 2)"),
    ),
)
def test_parentheses_around_filter_text(
    default_expr_renderer: DefaultSqlExpressionRenderer,
    operator: SqlLogicalOperator,
    condition: str,
    expected_sql: str,
) -> None:
    """Text from a user keeps its parentheses unless it surely means the same without them."""
    actual = default_expr_renderer.render_sql_expr(
        SqlLogicalExpression.create(
            operator=operator,
            args=(
                SqlStringExpression.create("foo", requires_parenthesis=False),
                SqlStringExpression.create(condition, requires_parenthesis=True),
            ),
        )
    ).sql
    if actual != expected_sql:
        pytest.fail(f"Expected:\n{expected_sql}\n\nGot:\n{actual}")


def test_nested_conditions(default_expr_renderer: DefaultSqlExpressionRenderer) -> None:
    """An AND in an AND needs no parentheses, but an OR in an AND does."""
    a, b, c = (SqlStringExpression.create(name * 30, requires_parenthesis=False) for name in "abc")
    a_and_b = SqlLogicalExpression.create(SqlLogicalOperator.AND, (a, b))
    # An operator with only one condition has no meaning.
    b_or_c = SqlLogicalExpression.create(
        SqlLogicalOperator.OR, (SqlLogicalExpression.create(SqlLogicalOperator.OR, (b, c, a)),)
    )
    actual = default_expr_renderer.render_sql_expr(
        SqlLogicalExpression.create(SqlLogicalOperator.AND, (a_and_b, b_or_c))
    ).sql
    expected_sql = textwrap.dedent(
        f"""\
        {"a" * 30}
          AND {"b" * 30}
          AND (
            {"b" * 30}
            OR {"c" * 30}
            OR {"a" * 30}
          )"""
    )
    if actual != expected_sql:
        pytest.fail(f"Expected:\n{expected_sql}\n\nGot:\n{actual}")


def test_comment_in_case(default_expr_renderer: DefaultSqlExpressionRenderer) -> None:
    """A short CASE is on one line, unless a comment would hide the rest of it."""
    fare = SqlStringExpression.create("fare", requires_parenthesis=False)
    for condition, expected_sql in (
        ("a = 1", "CASE WHEN a = 1 THEN fare END"),
        ("a = 1 # b", "CASE\n  WHEN a = 1 # b\n    THEN fare\nEND"),
    ):
        actual = default_expr_renderer.render_sql_expr(
            SqlCaseExpression.create({SqlStringExpression.create(condition): fare})
        ).sql
        if actual != expected_sql:
            pytest.fail(f"Expected:\n{expected_sql}\n\nGot:\n{actual}")


def test_comment_in_window(default_expr_renderer: DefaultSqlExpressionRenderer) -> None:
    """A comment in a window must not hide the closing parenthesis."""
    actual = default_expr_renderer.render_sql_expr(
        SqlWindowFunctionExpression.create(
            sql_function=SqlWindowFunction.ROW_NUMBER,
            partition_by_args=(SqlStringExpression.create("a -- b"),),
        )
    ).sql
    expected_sql = "ROW_NUMBER() OVER (\n  PARTITION BY a -- b\n)"
    if actual != expected_sql:
        pytest.fail(f"Expected:\n{expected_sql}\n\nGot:\n{actual}")


def test_string_literal_expr(default_expr_renderer: DefaultSqlExpressionRenderer) -> None:  # noqa: D103
    actual = default_expr_renderer.render_sql_expr(SqlStringLiteralExpression.create("foo")).sql
    assert actual == "'foo'"


def test_is_null_expr(default_expr_renderer: DefaultSqlExpressionRenderer) -> None:  # noqa: D103
    actual = default_expr_renderer.render_sql_expr(
        SqlIsNullExpression.create(SqlStringExpression.create("foo", requires_parenthesis=False))
    ).sql
    assert actual == "foo IS NULL"


def test_date_trunc_expr(default_expr_renderer: DefaultSqlExpressionRenderer) -> None:  # noqa: D103
    actual = default_expr_renderer.render_sql_expr(
        SqlDateTruncExpression.create(time_granularity=TimeGranularity.MONTH, arg=SqlStringExpression.create("ds"))
    ).sql
    assert actual == "DATE_TRUNC('month', ds)"


def test_extract_expr(default_expr_renderer: DefaultSqlExpressionRenderer) -> None:  # noqa: D103
    actual = default_expr_renderer.render_sql_expr(
        SqlExtractExpression.create(date_part=DatePart.DOY, arg=SqlStringExpression.create("ds"))
    ).sql
    assert actual == "EXTRACT(doy FROM ds)"


def test_ratio_computation_expr(default_expr_renderer: DefaultSqlExpressionRenderer) -> None:  # noqa: D103
    actual = default_expr_renderer.render_sql_expr(
        SqlRatioComputationExpression.create(
            numerator=SqlAggregateFunctionExpression.create(
                SqlFunction.SUM,
                sql_function_args=[SqlStringExpression.create(sql_expr="1", requires_parenthesis=False)],
            ),
            denominator=SqlColumnReferenceExpression.create(
                SqlColumnReference(column_name="divide_by_me", table_alias="a")
            ),
        ),
    ).sql
    assert actual == "CAST(SUM(1) AS DOUBLE) / CAST(NULLIF(a.divide_by_me, 0) AS DOUBLE)"


def test_expr_rewrite(default_expr_renderer: DefaultSqlExpressionRenderer) -> None:  # noqa: D103
    expr = SqlLogicalExpression.create(
        operator=SqlLogicalOperator.AND,
        args=(
            SqlColumnReferenceExpression.create(SqlColumnReference("a", "col0")),
            SqlColumnReferenceExpression.create(SqlColumnReference("a", "col1")),
        ),
    )

    column_replacements = SqlColumnReplacements(
        {
            SqlColumnReference("a", "col0"): SqlStringExpression.create("foo", requires_parenthesis=False),
            SqlColumnReference("a", "col1"): SqlStringExpression.create("bar", requires_parenthesis=False),
        }
    )
    expr_rewritten = expr.rewrite(column_replacements)
    assert default_expr_renderer.render_sql_expr(expr_rewritten).sql == "foo AND bar"


def test_between_expr(default_expr_renderer: DefaultSqlExpressionRenderer) -> None:  # noqa: D103
    actual = default_expr_renderer.render_sql_expr(
        SqlBetweenExpression.create(
            column_arg=SqlColumnReferenceExpression.create(SqlColumnReference("a", "col0")),
            start_expr=SqlCastToTimestampExpression.create(
                arg=SqlStringLiteralExpression.create(
                    literal_value="2020-01-01",
                )
            ),
            end_expr=SqlCastToTimestampExpression.create(
                arg=SqlStringLiteralExpression.create(
                    literal_value="2020-01-10",
                )
            ),
        )
    ).sql
    assert actual == "a.col0 BETWEEN CAST('2020-01-01' AS TIMESTAMP) AND CAST('2020-01-10' AS TIMESTAMP)"


def test_window_function_expr(  # noqa: D103
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    default_expr_renderer: DefaultSqlExpressionRenderer,
) -> None:
    partition_by_args = (
        SqlColumnReferenceExpression.create(SqlColumnReference("b", "col0")),
        SqlColumnReferenceExpression.create(SqlColumnReference("b", "col1")),
    )
    order_by_args = (
        SqlWindowOrderByArgument(
            expr=SqlColumnReferenceExpression.create(SqlColumnReference("a", "col0")),
            descending=True,
            nulls_last=False,
        ),
        SqlWindowOrderByArgument(
            expr=SqlColumnReferenceExpression.create(SqlColumnReference("b", "col0")),
            descending=False,
            nulls_last=True,
        ),
    )

    rendered_sql_lines: List[str] = []

    for num_partition_by_args in range(3):
        rendered_sql_lines.append(f"-- Window function with {num_partition_by_args} PARTITION BY items(s)")
        rendered_sql_lines.append(
            default_expr_renderer.render_sql_expr(
                SqlWindowFunctionExpression.create(
                    sql_function=SqlWindowFunction.FIRST_VALUE,
                    sql_function_args=[SqlColumnReferenceExpression.create(SqlColumnReference("a", "col0"))],
                    partition_by_args=partition_by_args[:num_partition_by_args],
                    order_by_args=(),
                )
            ).sql,
        )
        rendered_sql_lines.append("")

    for num_order_by_args in range(3):
        rendered_sql_lines.append(f"-- Window function with {num_order_by_args} ORDER BY items(s)")
        rendered_sql_lines.append(
            default_expr_renderer.render_sql_expr(
                SqlWindowFunctionExpression.create(
                    sql_function=SqlWindowFunction.FIRST_VALUE,
                    sql_function_args=[SqlColumnReferenceExpression.create(SqlColumnReference("a", "col0"))],
                    partition_by_args=(),
                    order_by_args=order_by_args[:num_order_by_args],
                )
            ).sql,
        )
        rendered_sql_lines.append("")

    rendered_sql_lines.append("-- Window function with PARTITION BY and ORDER BY items")
    rendered_sql_lines.append(
        default_expr_renderer.render_sql_expr(
            SqlWindowFunctionExpression.create(
                sql_function=SqlWindowFunction.FIRST_VALUE,
                sql_function_args=[SqlColumnReferenceExpression.create(SqlColumnReference("a", "col0"))],
                partition_by_args=partition_by_args,
                order_by_args=order_by_args,
            )
        ).sql
    )

    assert_str_snapshot_equal(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        snapshot_id="rendered_sql",
        snapshot_str="\n".join(rendered_sql_lines),
    )


def test_add_quarter_with_relative_position() -> None:
    """A zero-based position in a quarterly spine is (row number - 1) * 3 months."""
    import duckdb

    count = SqlArithmeticExpression.create(
        SqlIntegerExpression.create(2), SqlArithmeticOperator.SUBTRACT, SqlIntegerExpression.create(1)
    )
    expr = SqlAddTimeExpression.create(SqlStringExpression.create("DATE '2025-01-01'"), count, TimeGranularity.QUARTER)
    with duckdb.connect() as db:
        assert db.execute(f"SELECT {expr.accept(DuckDbSqlExpressionRenderer()).sql}").fetchall() == [
            (datetime.datetime(2025, 4, 1),)
        ]
    assert expr.accept(DefaultSqlExpressionRenderer()).sql == "DATEADD(month, ((2 - 1) * 3), DATE '2025-01-01')"
    assert expr.accept(PostgresSqlExpressionRenderer()).sql == (
        "DATE '2025-01-01' + MAKE_INTERVAL(months => CAST (((2 - 1) * 3) AS INTEGER))"
    )
