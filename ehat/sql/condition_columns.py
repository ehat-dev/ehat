from __future__ import annotations

import logging
from typing import FrozenSet, Optional

import sqlglot
from ehat_semantics.errors.error_classes import UnsupportedEngineFeatureError
from ehat_semantics.sql.sql_exprs import SqlColumnReference, SqlExpressionNode
from sqlglot import expressions as exp
from sqlglot.errors import SqlglotError

from ehat.sql.render.duckdb_renderer import DuckDbSqlExpressionRenderer

logger = logging.getLogger(__name__)

# A comparison is only understood if both sides have nothing else than this. All of these are NULL if a part is NULL.
# Others aren't safe, e.g. databases read `x = 'a' IS NOT TRUE` as `(x = 'a') IS NOT TRUE`, but SQLGlot doesn't.
_VALUE_KEYS = frozenset(
    (
        "add",
        "boolean",
        "cast",
        "column",
        "datatype",
        "datetrunc",
        "identifier",
        "interval",
        "literal",
        "lower",
        "neg",
        "paren",
        "sub",
        "var",
    )
)
_COMPARISON_KEYS = frozenset(("eq", "neq", "gt", "gte", "lt", "lte", "like"))


def parse_sql_expression(expression: SqlExpressionNode) -> Optional[exp.Expr]:
    """Return the parsed expression, or None if it isn't certain what it means."""
    try:
        # SQLGlot can read how this writes a shifted date: `x - INTERVAL 7 day`.
        sql = DuckDbSqlExpressionRenderer().render_sql_expr(expression).sql
        # In some engines, a backslash in a string changes where the string ends.
        return sqlglot.parse_one(sql) if "\\" not in sql else None
    # DuckDB doesn't have all features of other engines, e.g. rounding to a nanosecond.
    except (SqlglotError, RecursionError, UnsupportedEngineFeatureError):
        logger.debug("Can't read an expression", exc_info=True)
        return None


def find_columns_with_value(condition: SqlExpressionNode) -> FrozenSet[SqlColumnReference]:
    """Return the columns for which the condition is never true if the column is NULL.

    e.g. `trips.day >= '2025-01-01' AND (trips.fare > 5 OR trips.fare < 1 OR trips.bike IS NULL)` -> `trips.day`

    The table alias is empty if the condition doesn't have it. It's fine to miss a column.
    """
    parsed_condition = parse_sql_expression(condition)
    if parsed_condition is None:
        return frozenset()
    try:
        return _columns_with_value(parsed_condition)
    except RecursionError:
        logger.debug("The condition is too long", exc_info=True)
        return frozenset()


def _columns_with_value(condition: exp.Expr) -> FrozenSet[SqlColumnReference]:
    key = condition.key
    if key == "paren":
        return _columns_with_value(condition.this)
    if key == "and":
        return _columns_with_value(condition.this) | _columns_with_value(condition.expression)
    if key == "or":
        return _columns_with_value(condition.this) & _columns_with_value(condition.expression)
    if key == "not" and condition.this.key == "is" and condition.this.expression.key == "null":
        return _columns_in_values(condition.this.this)
    # If a side of a comparison is NULL, the comparison is NULL, and so is `NOT ...`.
    test = condition.this.unnest() if key == "not" else condition
    if test.key == "column":
        return _columns_in_values(test)
    if test.key in _COMPARISON_KEYS:
        return _columns_in_values(test.this, test.expression)
    # Only the tested value counts, as e.g. `5 NOT BETWEEN 7 AND NULL` is true. `NULL NOT IN (...)` is true if the list is
    # empty, and ClickHouse has a setting that makes it true for any list. An `IN` with a subquery has no expressions.
    if test.key == "between" or (condition.key == "in" and condition.expressions):
        return _columns_in_values(test.this)
    return frozenset()


def _columns_in_values(*values: exp.Expr) -> FrozenSet[SqlColumnReference]:
    """Return the columns in the values, or nothing if one of the values isn't understood."""
    if any(node.key not in _VALUE_KEYS for value in values for node in value.find_all(exp.Expression)):
        return frozenset()
    return frozenset(
        SqlColumnReference(table_alias=column.text("table"), column_name=column.text("this"))
        for value in values
        for column in value.find_all(exp.Column)
    )
