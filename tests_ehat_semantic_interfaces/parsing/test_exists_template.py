"""Tests finding `EXISTS(order__tags WHERE ...)` in the SQL template of a filter."""

from __future__ import annotations

import logging
from typing import Optional, Sequence, Tuple

import pytest

from ehat_semantic_interfaces.call_parameter_sets import InvalidExistsException
from ehat_semantic_interfaces.implementations.filters.where_filter import PydanticWhereFilter
from ehat_semantic_interfaces.parsing.where_filter.exists_template import ExistsTemplate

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
        ("x = $a$it's $$ MAX_BY(a__b.c, d)$a$ AND EXISTS(a__b)", (("a__b", None),), None),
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
        ("# don't use MAX_BY(a__b.c, d)\nx AND EXISTS(a__b)", (("a__b", None),), None),
        ("x AND\n  // don't use MAX_BY(a__b.c, d) (\n EXISTS(a__b)", (("a__b", None),), None),
        # These are operators.
        ("a // b = 1 AND EXISTS(a__b) AND c // d = 1", (("a__b", None),), None),
        ("a # b = 1 AND EXISTS(a__b WHERE c // d = 1)", (("a__b", "c // d = 1"),), "a # b = 1 AND x0"),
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
        ("MAX_BY(status, shipped_at) || min_by(s.status, s.shipped_at, 3) || utils.max_by(a__b.c, d)", (), None),
        # A comment or text isn't a call, and the SQL for the warehouse next to one doesn't change.
        ("'MAX_BY(a__b.c, d)' || MAX_BY(c, (d)) || EXISTS(a__b)", (("a__b", None),), None),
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


def test_max_by() -> None:
    """The names can have any case and any space around them, and the condition is the same as in an `EXISTS`."""
    template = ExistsTemplate.parse(
        "COALESCE(MAX_BY(order__shipments.status, shipped_at), 'x') || EXISTS(a__b) || "
        "min_by( Order__Shipments .\n Carrier__Name , Shipped_At where note = '), (' )"
    )
    assert template.render(("x0", "x1", "x2")) == "COALESCE(x0, 'x') || x1 || x2"
    assert [call.sql for call in template.calls] == [
        "MAX_BY(order__shipments.status, shipped_at)",
        "EXISTS(a__b)",
        "MIN_BY(order__shipments.carrier__name, shipped_at WHERE note = '), (')",
    ]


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
        ("EXISTS(a__b WHERE c = 1\n# )\n)", "can't have a comment"),
        ("EXISTS(a__b WHERE EXISTS(c__d))", "can't have another EXISTS"),
        ("EXISTS(a__b WHERE {{ Dimension('a__c') }} = 1)", "without braces"),
        ("{{ EXISTS(a__b) }}", "isn't in braces"),
        ("EXISTS(a__b WHERE MAX_BY(c__d.e, f) = 1)", "can't have another EXISTS or MAX_BY"),
        ("MAX_BY(a__b.c, d WHERE MIN_BY(c__d.e, f) = 1)", "can't have another EXISTS or MAX_BY"),
        ("MAX_BY(a__b.c)", "It needs a field, and a field to order by: MAX_BY("),
        ("MIN_BY(a__b.c, d, 2)", "It needs a field, and a field to order by: MIN_BY("),
        ("MAX_BY(a__b.c, d DESC)", "It needs a field, and a field to order by"),
        ("MAX_BY(a__b.c + 1, d)", "It needs a field, and a field to order by"),
        ("MAX_BY(a__b.c, d WHERE )", "needs a condition after WHERE"),
        ("MAX_BY(a__b.c, d", "no closing parenthesis"),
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
