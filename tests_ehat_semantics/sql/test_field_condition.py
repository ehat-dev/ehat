from __future__ import annotations

import logging

import pytest
from ehat_semantics.sql.field_condition import FieldConditionError, parse_field_condition, replace_columns_with_null

logger = logging.getLogger(__name__)

_FIELD_NAMES = ("tag_name", "weight", "type", "date", "order", "end", "month", "label__status")


@pytest.mark.parametrize(
    "condition_sql, expected_sql, expected_field_names",
    (
        ("tag_name = 'weight'", "tag_name = 'weight'", ("tag_name",)),
        ("TAG_NAME = 'Gift' OR \"weight\" > 2", "tag_name = 'Gift' OR weight > 2", ("tag_name", "weight")),
        ("label__status IS NULL", "label__status IS NULL", ("label__status",)),
        # Names that some warehouses need in quotes are marked.
        (
            '`order` = 1 AND "order" = 2 AND order = 3',
            '(("order")) = 1 AND (("order")) = 2 AND (("order")) = 3',
            ("order",),
        ),
        # Only the field `date` is found, not the type, the function or the text.
        ("date >= DATE '2020-01-01'", "date >= DATE '2020-01-01'", ("date",)),
        ("weight = CAST('1' AS date) AND DATE(tag_name) = 'date'", None, ("weight", "tag_name")),
        ("DATE_TRUNC('month', date) = '2020-01-01'", "DATE_TRUNC('month', date) = '2020-01-01'", ("date",)),
        ("DATEDIFF(day, tag_name, date) > 3", "DATEDIFF(day, tag_name, date) > 3", ("tag_name", "date")),
        ("CASE WHEN end = 1 THEN TRUE ELSE FALSE END", 'CASE WHEN (("end")) = 1 THEN TRUE ELSE FALSE END', ("end",)),
        ("EXTRACT(year FROM date) = 2020", "EXTRACT(year FROM date) = 2020", ("date",)),
        ("EXTRACT(month FROM tag_name) = 1 AND DATEADD(day, 1, tag_name) > 1", None, ("tag_name",)),
        ("month = 1 AND weight > DATE_TRUNC('month', month)", None, ("month", "weight")),
        # SQL that only some warehouses have.
        ("`tag_name` = 'x' AND date > DATE '2020-01-01'", None, ("tag_name", "date")),
        ("CASE WHEN tag_name ~ 'x' THEN 1 ELSE 0 END = 1", None, ("tag_name",)),
        ("tag_name ~ 'x' AND date > 3", None, ("tag_name", "date")),
        ("tag_name ~ '^g' AND weight > DATE '2020-01-01' - INTERVAL '1 day'", None, ("tag_name", "weight")),
        ("tag_name:key::text = 'x' AND weight::int = 1", None, ("tag_name", "weight")),
        ("my_schema.my_function(tag_name) AND true -- nope", None, ("tag_name",)),
        # Words that are only a part of the SQL
        ("date AT TIME ZONE 'UTC' > DATE '2020-01-01'", None, ("date",)),
        ("TRIM(BOTH ' ' FROM tag_name) = 'x'", None, ("tag_name",)),
        ("DATE_TRUNC(date, WEEK(MONDAY)) = '2020-01-06'", None, ("date",)),
        ("1 = 1", None, ()),
    ),
)
def test_fields(condition_sql: str, expected_sql: str | None, expected_field_names: tuple[str, ...]) -> None:
    """Without an expected SQL, only the names are checked."""
    condition = parse_field_condition(condition_sql, _FIELD_NAMES)
    assert condition.field_names == expected_field_names
    if expected_sql is not None:
        assert condition.sql == expected_sql


@pytest.mark.parametrize(
    "condition_sql, message",
    (
        ("status = 'open'", "status can't be used here"),
        ("status ~ 'open'", "status can't be used here"),
        ("weight > 1 AND lower(status) = 'open'", "status can't be used here"),
        ('tag_name = "gift"', '"gift" can\'t be used here. Use single quotes'),
        # The name of a date part is only fine without quotes, as in `DATEDIFF(day, ...)`.
        ('"day" = 1', '"day" can\'t be used here'),
        ("tags.tag_name = 'gift'", "tags can't be used here"),
        ("DATEDIFF(day, date, closed_at) > 1", "closed_at can't be used here"),
        ("COALESCE(monday, FALSE)", "monday can't be used here"),
        ("COALESCE(mondays, FALSE)", "mondays can't be used here"),
        ("WEEK(mondays) = 1", "mondays can't be used here"),
        ('WEEK("monday") = 1', '"monday" can\'t be used here'),
        ("DATE_TRUNC('week', \"monday\") = '2020-01-06'", '"monday" can\'t be used here'),
        ("DATE_TRUNC('week', monday) = '2020-01-06'", "monday can't be used here"),
        ("user = 'x'", "user can't be used here"),
        ("weight = (SELECT 1)", "can't have a SELECT"),
        ("weight = 1; DROP TABLE x", "can't have a SELECT or a semicolon"),
        ("SUM(weight) > 1", "can't have an aggregation"),
        ("tag_name = 'gift", "can't read this condition"),
        ("tag_name = 'x' AND COUNT(`weight`) > 1", "can't have an aggregation"),
        ("tag_name ~ 'x' AND COUNT(*) > 1", "can't have an aggregation"),
        ("year = 2020 OR weight > 1", "year can't be used here"),
        ("tag_name ~ 'x' AND days > 5", "days can't be used here"),
        # No parser can read this, so it's not possible to tell what `date` is.
        ("tag_name <<<>>> 'x' AND date > 3", 'Write "date" for the field'),
    ),
)
def test_errors(condition_sql: str, message: str) -> None:  # noqa: D103
    with pytest.raises(FieldConditionError) as exception_info:
        parse_field_condition(condition_sql, _FIELD_NAMES)
    assert message in str(exception_info.value)


@pytest.mark.parametrize(
    "expr_sql, expected_sql",
    (
        ("FALSE", "FALSE"),
        ("NOT FALSE", "NOT FALSE"),
        ("FALSE OR status = 'status'", "FALSE OR NULL = 'status'"),
        ("CASE WHEN FALSE THEN 'gift' ELSE 'other' END", "CASE WHEN FALSE THEN 'gift' ELSE 'other' END"),
        ("CASE WHEN FALSE THEN status ELSE 'other' END", "CASE WHEN FALSE THEN NULL ELSE 'other' END"),
        ("FALSE OR lower(orders.status) = 'x' OR date > 3", "FALSE OR lower(NULL) = 'x' OR NULL > 3"),
        ("FALSE OR `my status` = 'x'", "FALSE OR NULL = 'x'"),
        ("FALSE OR status ~ 'x'", "FALSE OR NULL ~ 'x'"),
        ("COALESCE(status, 'none') || 'x'", "COALESCE(NULL, 'none') || 'x'"),
        # The value is always NULL.
        ("CASE WHEN FALSE THEN amount END", None),
        ("(CASE WHEN FALSE THEN amount ELSE (CASE WHEN FALSE THEN NULL ELSE weight END) END)", None),
    ),
)
def test_replace_columns_with_null(expr_sql: str, expected_sql: str | None) -> None:  # noqa: D103
    assert replace_columns_with_null(expr_sql) == expected_sql


@pytest.mark.parametrize(
    "expr_sql, message",
    (
        # It's a text in BigQuery, and a column in PostgreSQL.
        ("CASE WHEN FALSE THEN 'gift' ELSE \"other\" END", '"other" can be a text or a column'),
        ("FALSE OR DATEDIFF(day, created_at, closed_at) > 1", "can't tell if `closed_at` is a column"),
        ("FALSE OR payload.a.b.c.d.e = 1", "can't tell if `d` is a column"),
        ("FALSE OR any_match(tags, t -> t = 'x')", "can't tell if `t` is a column"),
        # The columns of the other table aren't NULL.
        ("FALSE OR EXISTS (SELECT 1 FROM tags WHERE tag_id = id)", "can't have a SELECT"),
        ("FALSE OR status <<<>>> 1", "can't read the SQL"),
    ),
)
def test_replace_columns_with_null_errors(expr_sql: str, message: str) -> None:  # noqa: D103
    with pytest.raises(FieldConditionError) as exception_info:
        replace_columns_with_null(expr_sql)
    assert message in str(exception_info.value)
