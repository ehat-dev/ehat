from __future__ import annotations

import logging

import pytest
from ehat_semantics.sql.sql_exprs import (
    SqlBetweenExpression,
    SqlColumnReferenceExpression,
    SqlDateTruncExpression,
    SqlExpressionNode,
    SqlStringExpression,
    SqlStringLiteralExpression,
)

from ehat.protocols.sql_client import SqlClient
from ehat.sql.render.big_query import BigQuerySqlExpressionRenderer
from ehat.sql.render.clickhouse import ClickHouseSqlExpressionRenderer
from ehat.sql.render.databricks import DatabricksSqlExpressionRenderer
from ehat.sql.render.expr_renderer import DefaultSqlExpressionRenderer, SqlExpressionRenderer
from ehat.sql.render.redshift import RedshiftSqlExpressionRenderer
from ehat.sql.render.snowflake import SnowflakeSqlExpressionRenderer
from ehat_semantic_interfaces.type_enums.time_granularity import TimeGranularity

logger = logging.getLogger(__name__)

_COLUMN = SqlColumnReferenceExpression.from_column_reference("events", "happened_at")


def _date_range(
    grain: TimeGranularity, start: str, end: str, truncated_expr: SqlExpressionNode = _COLUMN
) -> SqlBetweenExpression:
    return SqlBetweenExpression.create(
        column_arg=SqlDateTruncExpression.create(grain, truncated_expr),
        start_expr=SqlStringLiteralExpression.create(start),
        end_expr=SqlStringLiteralExpression.create(end),
    )


@pytest.mark.duckdb_only
@pytest.mark.parametrize("column_type", ["DATE", "TIMESTAMP", "TIMESTAMP WITH TIME ZONE"])
@pytest.mark.parametrize(
    "grain, start, end, expect_truncation",
    [
        (TimeGranularity.DAY, "2020-01-31", "2020-02-29", False),
        (TimeGranularity.WEEK, "2020-01-27", "2020-02-24", False),
        (TimeGranularity.MONTH, "2020-02-01", "2020-02-29", False),
        (TimeGranularity.QUARTER, "2020-01-01", "2020-01-01", False),
        (TimeGranularity.YEAR, "2020-01-01", "2020-12-31", False),
        (TimeGranularity.HOUR, "2020-01-31 00:00:00", "2020-02-29 23:59:59", False),
        # A start inside of a period leaves out the whole period.
        (TimeGranularity.MONTH, "2020-01-15", "2020-02-29", True),
        # A time of day would be cut off when it's compared with a date column.
        (TimeGranularity.HOUR, "2020-01-31 00:00:00", "2020-02-29 00:59:59", True),
        (TimeGranularity.HOUR, "2020-01-31 05:00:00", "2020-02-29 23:59:59", True),
    ],
)
def test_range_selects_same_rows_as_truncated_column(
    sql_client: SqlClient, column_type: str, grain: TimeGranularity, start: str, end: str, expect_truncation: bool
) -> None:
    """A range of whole days is compared with the column itself, and selects the same rows as DATE_TRUNC."""
    condition = sql_client.sql_plan_renderer.expr_renderer.render_sql_expr(_date_range(grain, start, end)).sql
    if ("DATE_TRUNC" in condition) is not expect_truncation:
        pytest.fail(f"Expected {expect_truncation=} in: {condition}")

    def select_count_and_limits(where: str) -> tuple[tuple[object, ...], ...]:
        # One value every 30 minutes from 2019 to 2021, the last moment of the last day, and NULL.
        return sql_client.query(
            f"""
            SELECT COUNT(*), MIN(happened_at), MAX(happened_at) FROM (
              SELECT CAST(x AS {column_type}) AS happened_at
              FROM generate_series(TIMESTAMP '2018-12-25', TIMESTAMP '2021-01-10', INTERVAL 30 MINUTE) AS s(x)
              UNION ALL SELECT CAST(TIMESTAMP '2020-02-29 23:59:59.999999' AS {column_type})
              UNION ALL SELECT NULL
            ) events
            WHERE {where}
            """
        ).rows

    expected = select_count_and_limits(f"DATE_TRUNC('{grain.value}', events.happened_at) BETWEEN '{start}' AND '{end}'")
    actual = select_count_and_limits(condition)
    if actual != expected or expected[0][0] == 0:
        pytest.fail(f"Expected {expected}, got {actual} for: {condition}")


def test_range_on_calculated_date() -> None:
    """A calculated date is evaluated once, since it can be costly or random."""
    date_range = _date_range(
        TimeGranularity.DAY, "2020-01-01", "2020-01-02", SqlStringExpression.create("random_date()")
    )
    actual = DefaultSqlExpressionRenderer().render_sql_expr(date_range).sql
    if actual != "DATE_TRUNC('day', random_date()) BETWEEN '2020-01-01' AND '2020-01-02'":
        pytest.fail(f"Expected the calculated date once, got: {actual}")


@pytest.mark.parametrize(
    "renderer, expected",
    [
        (
            BigQuerySqlExpressionRenderer(),
            "events.happened_at >= '2020-01-01' AND events.happened_at < '2020-01-03'",
        ),
        # Databricks truncates text columns too, so the cast keeps them from being compared as text.
        (
            DatabricksSqlExpressionRenderer(),
            "events.happened_at >= CAST('2020-01-01' AS TIMESTAMP)"
            " AND events.happened_at < CAST('2020-01-03' AS TIMESTAMP)",
        ),
        (
            ClickHouseSqlExpressionRenderer(),
            "toStartOfDay(events.happened_at) BETWEEN '2020-01-01' AND '2020-01-02'",
        ),
        # Redshift truncates a TIMESTAMPTZ to a TIMESTAMP, maybe in another time zone than the one of the session.
        (
            RedshiftSqlExpressionRenderer(),
            "DATE_TRUNC('day', events.happened_at) BETWEEN '2020-01-01' AND '2020-01-02'",
        ),
        # Snowflake compares TIMESTAMP_TZ values by instant, but truncates them by their own offset.
        (
            SnowflakeSqlExpressionRenderer(),
            "DATE_TRUNC('day', events.happened_at) BETWEEN '2020-01-01' AND '2020-01-02'",
        ),
    ],
)
def test_range_per_database(renderer: SqlExpressionRenderer, expected: str) -> None:
    """Only some databases can compare the column itself for every type that DATE_TRUNC accepts."""
    actual = renderer.render_sql_expr(_date_range(TimeGranularity.DAY, "2020-01-01", "2020-01-02")).sql
    if actual != expected:
        pytest.fail(f"Expected {expected}, got {actual}")
