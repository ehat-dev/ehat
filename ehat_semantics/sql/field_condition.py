"""Finds the fields in a SQL condition that has them by name, without Jinja."""

from __future__ import annotations

import logging
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Optional, Tuple

import sqlglot
import sqlglot.expressions as exp
from ehat_semantics.sql.reserved_words import mark_name_in_filter
from sqlglot.errors import SqlglotError
from sqlglot.tokens import Token, TokenType

from ehat_semantic_interfaces.type_enums import DatePart, TimeGranularity

logger = logging.getLogger(__name__)

# Words that functions and intervals use without quotes, e.g. in `DATEDIFF(day, created_at, closed_at)`.
_DATE_WORDS = frozenset(
    word + suffix
    for word in (
        *(grain.value for grain in TimeGranularity),
        *(date_part.value for date_part in DatePart),
        *("epoch", "isoweek", "isoyear", "isodow", "dayofweek", "dayofyear", "weekday"),
    )
    for suffix in ("", "s")
)
# BigQuery has e.g. `DATE_TRUNC(created_at, WEEK(MONDAY))`.
_WEEKDAYS = frozenset(("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"))
_NAME_TOKEN_TYPES = (TokenType.VAR, TokenType.IDENTIFIER)
# SQL such as `tag_name ~ 'gift'` or `payload:key` is only valid in some of them. The first one is the default dialect.
_DIALECTS = ("", "postgres", "snowflake", "databricks", "bigquery")
_LITERAL_TOKEN_TYPES = (TokenType.STRING, TokenType.NUMBER)
# A name after one of these isn't a column, e.g. `key` in `payload:key` or `text` in `weight::text`.
_TOKEN_TYPES_BEFORE_OTHER_NAMES = (TokenType.DOT, TokenType.COLON, TokenType.DCOLON, TokenType.ALIAS)


class _ConditionTokenizer(sqlglot.Tokenizer):
    """Also reads names in backticks, which BigQuery and Databricks use."""

    IDENTIFIERS = ['"', "`"]


class FieldConditionError(ValueError):
    """The condition can't be used. The message says what to change."""


@dataclass(frozen=True)
class FieldCondition:
    """A condition that only has known fields."""

    # Names that need quotes in some warehouses are marked. See `mark_name_in_filter`.
    sql: str
    field_names: Tuple[str, ...]


def parse_field_condition(condition_sql: str, field_names: Collection[str]) -> FieldCondition:
    """Find the fields in the condition, or raise a `FieldConditionError`.

    The SQL can have operators and functions of any warehouse, so this mostly looks at the tokens, which are similar in all
    of them. e.g. for the fields `tag_name` and `type`:

        "lower(tag_name) ~ 'gift' AND type = 1" -> `lower(tag_name) ~ 'gift' AND (("type")) = 1`
        "status = 'open'" -> error as `status` isn't a field
    """
    try:
        tokens = _ConditionTokenizer().tokenize(condition_sql)
    except SqlglotError as e:
        raise FieldConditionError(f"ehat can't read this condition: {condition_sql}") from e
    _check_statement(tokens)

    column_starts = _find_column_starts(condition_sql)
    used_field_names: dict[str, None] = {}
    unknown_names: dict[str, None] = {}
    sql_parts: list[str] = []
    sql_part_start = 0
    for index, token in enumerate(tokens):
        name = token.text.lower()
        previous_type = tokens[index - 1].token_type if index > 0 else None
        next_type = tokens[index + 1].token_type if index + 1 < len(tokens) else None
        if (
            token.token_type in _LITERAL_TOKEN_TYPES
            or _is_function(tokens, index)
            or previous_type in _TOKEN_TYPES_BEFORE_OTHER_NAMES
        ):
            continue
        is_argument = previous_type in (TokenType.L_PAREN, TokenType.COMMA) and next_type in (
            TokenType.R_PAREN,
            TokenType.COMMA,
        )
        is_date_word = token.token_type is not TokenType.IDENTIFIER and name in _DATE_WORDS
        if token.token_type not in _NAME_TOKEN_TYPES or is_date_word:
            # A word such as `date` or `month` can be a field or a part of the SQL.
            if column_starts is not None:
                # The third argument of `DATEDIFF(day, created_at, date)` isn't a column in the default dialect.
                if token.start not in column_starts and not (is_argument and name in field_names):
                    continue
            elif name not in field_names or next_type is TokenType.STRING:
                continue
            elif not is_argument:
                raise FieldConditionError(f'It\'s not clear if `{name}` is the field. Write "{name}" for the field.')

        if name in field_names:
            used_field_names[name] = None
            sql_parts.extend((condition_sql[sql_part_start : token.start], mark_name_in_filter(name)))
            sql_part_start = token.end + 1
        # e.g. `day` is fine in `DATEDIFF(day, created_at, closed_at)`, but not in `day = 1`.
        elif is_date_word and is_argument:
            continue
        elif (
            name in _WEEKDAYS
            and token.token_type is TokenType.VAR
            and index >= 2
            and tokens[index - 2].text.lower() == "week"
            and previous_type is TokenType.L_PAREN
            and next_type is TokenType.R_PAREN
        ):
            continue
        # A word that's a part of the SQL, e.g. `AT` and `ZONE` in `tagged_at AT TIME ZONE 'UTC'`.
        elif (
            column_starts is not None
            and token.start not in column_starts
            and token.token_type is TokenType.VAR
            and not is_argument
        ):
            continue
        else:
            unknown_names[condition_sql[token.start : token.end + 1]] = None

    if unknown_names:
        quotes_hint = (
            " Use single quotes for a text, such as 'gift'." if any('"' in name for name in unknown_names) else ""
        )
        raise FieldConditionError(f"{', '.join(unknown_names)} can't be used here.{quotes_hint}")
    return FieldCondition(
        sql="".join((*sql_parts, condition_sql[sql_part_start:])), field_names=tuple(used_field_names)
    )


def _check_statement(tokens: Sequence[Token]) -> None:
    token_types = {token.token_type for token in tokens}
    if TokenType.SELECT in token_types or TokenType.SEMICOLON in token_types:
        raise FieldConditionError("The condition can't have a SELECT or a semicolon.")


def _is_function(tokens: Sequence[Token], index: int) -> bool:
    """e.g. for `lower` in `lower(tag_name)`, and for `NET` in `NET.HOST(tag_name)`."""
    while index + 2 < len(tokens) and tokens[index + 1].token_type is TokenType.DOT:
        index += 2
    return index + 1 < len(tokens) and tokens[index + 1].token_type is TokenType.L_PAREN


def _parse_expression(sql: str) -> Optional[exp.Expr]:
    for dialect in _DIALECTS:
        try:
            return sqlglot.parse_one(sql, dialect=dialect)
        except SqlglotError:
            pass
    return None


def _find_column_starts(condition_sql: str) -> Optional[Collection[int]]:
    """Return where the columns are, or `None` if the SQL can't be parsed.

    The type of a token doesn't tell if it's a column, e.g. for `date = CAST(created_at AS date)`.
    """
    expression = _parse_expression(condition_sql)
    if expression is None:
        return None
    if expression.find(exp.AggFunc) is not None:
        raise FieldConditionError(
            "The condition is about one row, so it can't have an aggregation. To count rows, define a metric for the "
            "count and use it in the filter, such as {{ Metric('tag_count', ['order']) }} >= 3."
        )
    # With the names before a dot, e.g. `tags` in `tags.tag_name`.
    return frozenset(
        part.meta["start"]
        for column in expression.find_all(exp.Column)
        for part in column.parts
        if "start" in part.meta
    )


def replace_columns_with_null(expr_sql: str) -> Optional[str]:
    """Return the SQL for a row where all columns are NULL, or `None` if the value is NULL then.

    e.g. `CASE WHEN FALSE THEN 'gift' WHEN status = 'open' THEN 'open' ELSE 'other' END`
        -> `CASE WHEN FALSE THEN 'gift' WHEN NULL = 'open' THEN 'open' ELSE 'other' END`

    Raises a `FieldConditionError` if it's not certain which names are columns.
    """
    try:
        tokens = _ConditionTokenizer().tokenize(expr_sql)
    except SqlglotError as e:
        raise FieldConditionError("ehat can't read the SQL.") from e
    _check_statement(tokens)
    expression = _parse_expression(expr_sql)
    if expression is None:
        raise FieldConditionError("ehat can't read the SQL.")

    columns = tuple(expression.find_all(exp.Column))
    for column in columns:
        if any("start" not in part.meta for part in column.parts):
            raise FieldConditionError(f"ehat can't tell where `{column.name}` is in the SQL.")
    column_ranges = sorted((column.parts[0].meta["start"], column.parts[-1].meta["end"] + 1) for column in columns)
    for index, token in enumerate(tokens):
        if token.token_type not in _NAME_TOKEN_TYPES or _is_function(tokens, index):
            continue
        name = expr_sql[token.start : token.end + 1]
        # BigQuery and Databricks read it as a text, and others as a column.
        if name.startswith('"'):
            raise FieldConditionError(
                f"{name} can be a text or a column. Use single quotes for a text, such as 'gift'."
            )
        # e.g. in `DATEDIFF(day, created_at, closed_at)`, which some parsers read in another way.
        if not any(start <= token.start < end for start, end in column_ranges):
            raise FieldConditionError(f"ehat can't tell if `{name}` is a column.")

    if _is_null_without_columns(expression):
        return None
    sql_parts: list[str] = []
    sql_part_start = 0
    for start, end in column_ranges:
        sql_parts.extend((expr_sql[sql_part_start:start], "NULL"))
        sql_part_start = end
    return "".join((*sql_parts, expr_sql[sql_part_start:]))


def _is_null_without_columns(expression: exp.Expr) -> bool:
    """e.g. for `CASE WHEN ... THEN status END`. Some warehouses would use the wrong type for a `CASE` with only NULL."""
    if expression.key == "paren":
        return _is_null_without_columns(expression.this)
    if expression.key == "case":
        default = expression.args.get("default")
        return all(_is_null_without_columns(branch.args["true"]) for branch in expression.args["ifs"]) and (
            default is None or _is_null_without_columns(default)
        )
    return expression.key in ("column", "null")
