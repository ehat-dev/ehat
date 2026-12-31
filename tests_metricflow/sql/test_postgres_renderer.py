from __future__ import annotations

import pytest
from metricflow_semantics.sql.sql_exprs import (
    SqlAddTimeExpression,
    SqlColumnReference,
    SqlColumnReferenceExpression,
    SqlIntegerExpression,
    SqlSubtractTimeIntervalExpression,
)

from metricflow.sql.render.postgres import PostgresSqlExpressionRenderer
from metricflow_semantic_interfaces.type_enums.time_granularity import TimeGranularity


@pytest.mark.parametrize(
    "granularity, subtract_sql, add_sql",
    [
        (TimeGranularity.DAY, "MAKE_INTERVAL(days => 5)", "MAKE_INTERVAL(days => CAST (5 AS INTEGER))"),
        (TimeGranularity.HOUR, "MAKE_INTERVAL(hours => 5)", "MAKE_INTERVAL(hours => CAST (5 AS INTEGER))"),
        (TimeGranularity.MINUTE, "MAKE_INTERVAL(mins => 5)", "MAKE_INTERVAL(mins => CAST (5 AS INTEGER))"),
        (TimeGranularity.SECOND, "MAKE_INTERVAL(secs => 5)", "MAKE_INTERVAL(secs => CAST (5 AS INTEGER))"),
        (
            TimeGranularity.MILLISECOND,
            "MAKE_INTERVAL(secs => 5 * 0.001)",
            "MAKE_INTERVAL(secs => CAST (5 AS INTEGER) * 0.001)",
        ),
        (
            TimeGranularity.MICROSECOND,
            "MAKE_INTERVAL(secs => 5 * 0.000001)",
            "MAKE_INTERVAL(secs => CAST (5 AS INTEGER) * 0.000001)",
        ),
    ],
)
def test_interval_argument_names(granularity: TimeGranularity, subtract_sql: str, add_sql: str) -> None:
    """PostgreSQL's `make_interval` only accepts years, months, weeks, days, hours, mins and secs."""
    renderer = PostgresSqlExpressionRenderer()
    column = SqlColumnReferenceExpression.create(SqlColumnReference("a", "ts"))

    subtract_expr = SqlSubtractTimeIntervalExpression.create(arg=column, count=5, granularity=granularity)
    add_expr = SqlAddTimeExpression.create(
        arg=column, count_expr=SqlIntegerExpression.create(5), granularity=granularity
    )

    rendered = (renderer.render_sql_expr(subtract_expr).sql, renderer.render_sql_expr(add_expr).sql)
    expected = (f"a.ts - {subtract_sql}", f"a.ts + {add_sql}")
    if rendered != expected:
        pytest.fail(f"Expected {expected}, but got {rendered}")
