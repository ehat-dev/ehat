"""Tests finding `EXISTS(order__tags WHERE ...)` in the SQL template of a filter."""

from __future__ import annotations

import logging
from typing import Optional, Sequence, Tuple

import pytest

from ehat_semantic_interfaces.call_parameter_sets import EachCallParameterSet, InvalidExistsException
from ehat_semantic_interfaces.implementations.filters.where_filter import PydanticWhereFilter
from ehat_semantic_interfaces.parsing.where_filter.exists_template import ExistsTemplate, parse_each

logger = logging.getLogger(__name__)


@pytest.mark.parametrize(
    "template, expected_calls, expected_rendered",
    (
        ("EXISTS(order__tags)", (("order__tags", None),), "x0"),
        ("exists ( Order__Tags\n where a = 1 )", (("order__tags", "a = 1"),), "x0"),
        (
            "NOT EXISTS(order__tags WHERE (a = 1) OR b IN (2, 3)) AND (EXISTS(a__b__c) OR x)",
            (("order__tags", "(a = 1) OR b IN (2, 3)"), ("a__b__c", None)),
            "NOT x0 AND (x1 OR x)",
        ),
        # Parentheses and words in texts and quoted names don't count.
        (
            "EXISTS(a__b WHERE c = ') WHERE it''s (' AND \")\" = 1)",
            (("a__b", "c = ') WHERE it''s (' AND \")\" = 1"),),
            "x0",
        ),
        ("x = 'EXISTS(a__b)' AND EXISTS(a__b)", (("a__b", None),), "x = 'EXISTS(a__b)' AND x0"),
        ("x = $$it's EXISTS(a__b)$$ AND EXISTS(a__b)", (("a__b", None),), "x = $$it's EXISTS(a__b)$$ AND x0"),
        (
            "{{ Dimension('order__status') }} = 'open' OR EXISTS(order__tags WHERE c = '{{')",
            (("order__tags", "c = '{{'"),),
            "{{ Dimension('order__status') }} = 'open' OR x0",
        ),
        # Comments
        (
            "-- don't use EXISTS(a__b) (\nEXISTS(c__d) /* ( ' */ {# EXISTS(a__b) #}",
            (("c__d", None),),
            "-- don't use EXISTS(a__b) (\nx0 /* ( ' */ {# EXISTS(a__b) #}",
        ),
        (
            "EXISTS(a__b)OR EXISTS(a__b WHERE c = '\\\\')AND y",
            (("a__b", None), ("a__b", "c = '\\\\'")),
            "x0 OR x1 AND y",
        ),
        # SQL for the warehouse
        ("EXISTS (SELECT 1 FROM a__b WHERE c = 1)", (), None),
        ("EXISTS(WITH t AS (SELECT 1) SELECT * FROM t) OR EXISTS((SELECT 1))", (), None),
        ("exists(tags, tag -> tag = 'gift')", (), None),
        ("EXISTS(ARRAY[1, 2], x -> x = 1) OR EXISTS(tags::INT[], x -> x = 1)", (), None),
        ("EXISTS(CASE WHEN a THEN b ELSE c END, x -> x = 1)", (), None),
        ("EXISTS(tags || more_tags, x -> x = 1)", (), None),
        ("EXISTS(tags /* a */ -- b\n, x -> x = 1)", (), None),
        ("utils.exists(tags)", (), None),
        ("EXISTS(SELECT 1 FROM t WHERE c = 2 -- (\n) AND EXISTS(a__b)", (("a__b", None),), None),
        ("EXISTS(SELECT 1 FROM t WHERE EXISTS(SELECT 2)) AND EXISTS(a__b)", (("a__b", None),), None),
        ("not_exists(a__b) = 'it", (), None),
    ),
)
def test_valid_templates(
    template: str, expected_calls: Sequence[Tuple[str, Optional[str]]], expected_rendered: Optional[str]
) -> None:
    """Without an expected result, the SQL for the warehouse shouldn't change."""
    exists_template = ExistsTemplate.parse(template)
    assert [(call.path, call.condition) for call in exists_template.calls] == list(expected_calls)
    rendered = exists_template.render([f"x{index}" for index in range(len(exists_template.calls))])
    assert rendered == (expected_rendered or template.replace("EXISTS(a__b)", "x0"))


@pytest.mark.parametrize(
    "template, message",
    (
        ("EXISTS(tags)", "needs the entity"),
        ("EXISTS(a__b t WHERE t.c = 1)", "Can't read EXISTS("),
        ("EXISTS(a__b c = 1)", "Can't read EXISTS("),
        ("EXISTS(a__b WHERE )", "needs a condition after WHERE"),
        ("EXISTS(a__b WHERE (c = 1)", "no closing parenthesis"),
        ("EXISTS(a__b WHERE c = 'x)", "Can't find the end of a text"),
        ("EXISTS(a__b WHERE c = 'it\\'s')", "Can't find the end of a text"),
        ("EXISTS(a__b WHERE c = 1 -- )\n)", "can't have a comment"),
        ("EXISTS(a__b WHERE EXISTS(c__d))", "can't have another EXISTS"),
        ("EXISTS(a__b WHERE {{ Dimension('a__c') }} = 1)", "without braces"),
        ("{{ EXISTS(a__b) }}", "isn't in braces"),
    ),
)
def test_invalid_templates(template: str, message: str) -> None:  # noqa: D103
    with pytest.raises(InvalidExistsException) as exception_info:
        ExistsTemplate.parse(template)
    assert message in str(exception_info.value)


def test_call_parameter_sets() -> None:
    """The entity can be reached through others, and the fields of the row are found as before."""
    call_parameter_sets = PydanticWhereFilter(
        where_sql_template="EXISTS(order__customer__tags WHERE a = 1) OR {{ Dimension('order__status') }} = 'open'"
    ).call_parameter_sets(custom_granularity_names=())
    (exists_call,) = call_parameter_sets.exists_call_parameter_sets
    assert exists_call.entity.entity_reference.element_name == "customer"
    assert [entity.element_name for entity in exists_call.entity.entity_path] == ["order"]
    assert exists_call.collection_name == "tags"
    assert len(call_parameter_sets.dimension_call_parameter_sets) == 1


@pytest.mark.parametrize(
    "group_by_item, expected_path, expected_field_name, expected_condition, expected_text",
    (
        ("EACH(order__tags.tag_name)", "order__tags", "tag_name", None, "EACH(order__tags.tag_name)"),
        (
            " each ( Order__Tags . Tag_Name\n where a = ')' ) ",
            "order__tags",
            "tag_name",
            "a = ')'",
            "EACH(order__tags.tag_name WHERE a = ')')",
        ),
        # A field of a model that the tag links to
        ("EACH(a__b__c.d__e)", "a__b__c", "d__e", None, "EACH(a__b__c.d__e)"),
    ),
)
def test_valid_each(
    group_by_item: str,
    expected_path: str,
    expected_field_name: str,
    expected_condition: Optional[str],
    expected_text: str,
) -> None:
    """The path and the name of the field are in lower case, like in the manifest."""
    call = parse_each(group_by_item)
    assert call is not None
    assert (call.rows.path, call.field_name, call.rows.condition) == (
        expected_path,
        expected_field_name,
        expected_condition,
    )
    assert call.text == expected_text


@pytest.mark.parametrize("group_by_item", ("order__each", "each", "Dimension('order__status')", "metric_time__day"))
def test_other_group_by_items(group_by_item: str) -> None:  # noqa: D103
    assert parse_each(group_by_item) is None


@pytest.mark.parametrize(
    "group_by_item, message",
    (
        ("EACH(tags.a)", "needs the entity"),
        ("EACH(a__b)", "Can't read EACH(a__b). Write EACH("),
        ("EACH(a__b.c.d)", "Can't read EACH("),
        ("EACH(a__b.c) DESC", "Can't read EACH("),
        ("EACH(a__b.c", "no closing parenthesis"),
        ("EACH(a__b.c WHERE )", "needs a condition after WHERE"),
        ("EACH(a__b.c WHERE d = 'x)", "Can't find the end of a text in EXISTS or EACH"),
        ("EACH(a__b.c WHERE d = 1 /* x */)", "can't have a comment"),
        ("EACH(a__b.c WHERE {{ Dimension('a__c') }} = 1)", "in EACH by their name, without braces"),
        ("EXISTS(a__b)", "In a group-by, write EACH(a__b"),
        ("EACH(a__b.c WHERE EXISTS(d__e))", "EACH(a__b.c WHERE ...) can't have another EXISTS"),
    ),
)
def test_invalid_each(group_by_item: str, message: str) -> None:  # noqa: D103
    with pytest.raises(InvalidExistsException) as exception_info:
        parse_each(group_by_item)
    assert message in str(exception_info.value)


@pytest.mark.parametrize(
    "condition, other_condition, is_same",
    (
        ("weight > 2", " weight>2", True),
        ("Weight > 2 AND LOWER(a) = 'x'", "weight > 2 and lower( a )='x'", True),
        ("weight > 2", "weight > 3", False),
        ("a = 'x y'", "a = 'xy'", False),
        ("a = 'x'", "a = 'X'", False),
        ('"a" = 1', '"A" = 1', False),
        # Keys have upper and lower case in some warehouses.
        ("payload:Key = 1", "payload:key = 1", False),
        ("payload:a.Key = 1", "payload:a.key = 1", False),
        ("payload:Key::INT = 1", "payload:key::INT = 1", False),
        ("payload:Key::INT = 1", "payload:Key::int = 1", True),
        ("weight::INT > 0", "weight :: int > 0", True),
        ("weight < 1.5E3", "weight < 1.5e3", True),
        ("a = 12", "a = 1 2", False),
        ("a = 1", None, False),
    ),
)
def test_same_each(condition: str, other_condition: Optional[str], is_same: bool) -> None:
    """Fields with the same condition are about the same row, so the conditions are compared."""
    calls = []
    for text in (condition, other_condition):
        call = parse_each("EACH(a__b.c" + (f" WHERE {text})" if text is not None else ")"))
        assert call is not None
        calls.append(call)
    column_names = tuple(EachCallParameterSet.get_column_names(calls).values())
    if column_names != (("each_a__b__c",) if is_same else ("each_a__b__c", "each_a__b__c__2")):
        pytest.fail(f"Unexpected names: {column_names}")


def test_each_column_names() -> None:
    """Two paths and fields can have the same text when they're joined."""
    calls = tuple(
        parse_each(text) for text in ("EACH(a__b.c__d)", "EACH(a__b__c.d)", "EACH(a__b.c)", "EACH(a__b.c__d)")
    )
    column_names = tuple(EachCallParameterSet.get_column_names([call for call in calls if call is not None]).values())
    if column_names != ("each_a__b__c__d", "each_a__b__c__d__2", "each_a__b__c"):
        pytest.fail(f"Unexpected names: {column_names}")
