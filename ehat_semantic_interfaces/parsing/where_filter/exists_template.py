from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from ehat_semantic_interfaces.call_parameter_sets import (
    ExistsCallParameterSet,
    InvalidExistsException,
    MaxByCallParameterSet,
)
from ehat_semantic_interfaces.naming.keywords import DUNDER
from ehat_semantic_interfaces.parsing.where_filter.parameter_set_factory import ParameterSetFactory

logger = logging.getLogger(__name__)

# The start of what ehat reads between the parentheses, e.g. `order__tags` or `order__tags WHERE weight > 2`. Anything else is
# SQL for the warehouse, e.g. `SELECT 1 FROM tags`, `FROM tags` in DuckDB, or `tags, tag -> tag = 'gift'` in Databricks.
_EXISTS_BODY_START = r"\s*(?!(?:SELECT|WITH|VALUES|TABLE|FROM|CASE)\b)[A-Za-z_]\w*\b"
# Also if there's a comment before the comma.
_EXISTS_BODY_START += r"(?!(?:\s|--[^\n]*\n|/\*[\s\S]*?\*/)*[,.(:\[|])"
# e.g. `MAX_BY(order__shipments.`. Others are SQL for the warehouse, e.g. `MAX_BY(status, shipped_at)`.
_MAX_BY_START = r"\bM(?:AX|IN)_BY\s*\((?=\s*[A-Za-z_]\w*__\w+\s*\.)"
_CALL_START = re.compile(rf"\bEXISTS\s*\({_EXISTS_BODY_START}|{_MAX_BY_START}", re.IGNORECASE)

# The parts of a template that matter to find the end of a call. Parentheses in text, quoted names and comments don't
# count, e.g. in `EXISTS(order__tags WHERE tag_name = ':)')`. A function in a schema, e.g. `utils.exists(tags)`, is SQL for the
# warehouse. `# a` and `// a` are only comments if they're a whole line, as DuckDB divides with `a // b`, and PostgreSQL has
# operators such as `a # b`. Text can also be `$$it's$$` or `$tag$it's$tag$`.
_TOKEN = re.compile(
    rf"""
    (?P<text>'(?:[^']|'')*'|\$(?P<tag>\w*)\$.*?\$(?P=tag)\$)
    | (?P<name>"[^"]*"|`[^`]*`)
    | (?P<comment>--[^\n]*|(?m:^)[ \t]*(?:\#|//)[^\n]*|/\*.*?\*/|\{{\#.*?\#\}})
    | (?P<braces_open>\{{[{{%])
    | (?P<braces_close>[}}%]\}})
    | (?P<exists>(?<!\.)\bEXISTS\s*\()
    | (?P<max_by>(?<!\.){_MAX_BY_START})
    | (?P<open>\()
    | (?P<close>\))
    | (?P<unclosed_quote>['"`])
    """,
    re.IGNORECASE | re.VERBOSE | re.DOTALL,
)

# The text between the parentheses, e.g. `order__tags WHERE tag_name = 'gift'` -> `order__tags`, ` tag_name = 'gift'`.
_WHERE = r"\s*(?:\bWHERE\b(.*))?"
_EXISTS_BODY = re.compile(rf"\s*([A-Za-z_]\w*){_WHERE}", re.IGNORECASE | re.DOTALL)
# e.g. `order__shipments.status, shipped_at WHERE weight > 2`
_MAX_BY_BODY = re.compile(rf"\s*(\w+)\s*\.\s*(\w+)\s*,\s*([A-Za-z_]\w*){_WHERE}", re.IGNORECASE | re.DOTALL)


@dataclass(frozen=True)
class ExistsTemplate:
    """The SQL template of a filter or a dimension, split at each `EXISTS(order__tags WHERE ...)`.

    A dimension can also have `MAX_BY(order__shipments.status, shipped_at)` and `MIN_BY`. `EXISTS (SELECT ...)` and
    `MAX_BY(a, b)` are SQL for the warehouse, so they're left in the text.
    """

    # The text before, between and after the calls, so there is one more than there are calls.
    text_parts: Tuple[str, ...]
    calls: Tuple[ExistsCallParameterSet, ...]

    def render(self, replacements: Sequence[str]) -> str:
        """Return the template with a replacement for each of the calls."""
        sql = self.text_parts[0]
        for replacement, text_part in zip(replacements, self.text_parts[1:], strict=True):
            # A space isn't needed after a parenthesis, e.g. in `EXISTS(order__tags)OR`.
            separator = " " if re.match(r"\w", text_part) else ""
            sql += f"{replacement}{separator}{text_part}"
        return sql

    @staticmethod
    def parse(where_sql_template: str) -> ExistsTemplate:
        """Parse a template. Raises `InvalidExistsException` if the use of `EXISTS` or `MAX_BY` isn't valid."""
        # Others aren't parsed, so they can have any SQL.
        if _CALL_START.search(where_sql_template) is None:
            return ExistsTemplate(text_parts=(where_sql_template,), calls=())

        text_parts: List[str] = []
        calls: List[ExistsCallParameterSet] = []
        text_start = 0
        position = 0
        in_braces = False
        while (token := _TOKEN.search(where_sql_template, position)) is not None:
            position = token.end()
            _check_quotes(token)
            if token.lastgroup == "braces_open":
                in_braces = True
            elif token.lastgroup == "braces_close":
                in_braces = False
            elif token.lastgroup == "exists" or token.lastgroup == "max_by":
                body_end = _find_closing_parenthesis(where_sql_template, position)
                body = where_sql_template[position:body_end]
                position = body_end + 1
                call = (
                    _parse_exists_body(body)
                    if token.lastgroup == "exists"
                    else _parse_max_by_body(body, function_name=token[0][:6].upper())
                )
                if call is None:
                    continue
                if in_braces:
                    raise InvalidExistsException(
                        f"{call.function_name} isn't in braces. Write {call.sql} instead of {{{{ {call.sql} }}}}."
                    )
                text_parts.append(where_sql_template[text_start : token.start()])
                calls.append(call)
                text_start = position

        return ExistsTemplate(text_parts=(*text_parts, where_sql_template[text_start:]), calls=tuple(calls))


def _check_quotes(token: re.Match[str]) -> None:
    # Some warehouses read `\'` as a quote in the text, and others as the end of it. After `\\`, it's the end in all of them.
    if token.lastgroup == "unclosed_quote" or (
        token.lastgroup == "text" and re.search(r"(?<!\\)(?:\\\\)*\\'$", token[0]) is not None
    ):
        raise InvalidExistsException(
            "Can't find the end of a text in SQL with EXISTS or MAX_BY. Write a quote in a text as two quotes: 'it''s'. A text "
            "can't end with a single backslash."
        )


def _find_closing_parenthesis(where_sql_template: str, position: int) -> int:
    open_count = 1
    for token in _TOKEN.finditer(where_sql_template, position):
        _check_quotes(token)
        if token.lastgroup in ("open", "exists", "max_by"):
            open_count += 1
        elif token.lastgroup == "close":
            open_count -= 1
            if open_count == 0:
                return token.start()
    raise InvalidExistsException("An EXISTS( or MAX_BY( has no closing parenthesis.")


def _parse_exists_body(body: str) -> Optional[ExistsCallParameterSet]:
    """Parse what's between the parentheses. Returns `None` if it's SQL for the warehouse."""
    if re.match(_EXISTS_BODY_START, body, re.IGNORECASE) is None:
        return None
    match = _EXISTS_BODY.fullmatch(body)
    if match is None:
        raise InvalidExistsException(
            f"Can't read EXISTS({body}). Write EXISTS(order__tags) or EXISTS(order__tags WHERE tag_name = 'gift')."
        )

    entity_name, collection_name = _split_path(match[1].lower(), "EXISTS")
    return ExistsCallParameterSet(
        entity=ParameterSetFactory.create_entity(entity_name),
        collection_name=collection_name,
        condition=_check_condition(match[2], "EXISTS"),
    )


def _parse_max_by_body(body: str, function_name: str) -> MaxByCallParameterSet:
    match = _MAX_BY_BODY.fullmatch(body)
    if match is None:
        raise InvalidExistsException(
            f"Can't read {function_name}({body}). It needs a field, and a field to order by: "
            f"{function_name}(order__shipments.status, shipped_at) or "
            f"{function_name}(order__shipments.status, shipped_at WHERE weight > 2). For anything else than the name of a "
            f"field, define a dimension in the other semantic model."
        )
    entity_name, collection_name = _split_path(match[1].lower(), function_name)
    return MaxByCallParameterSet(
        entity=ParameterSetFactory.create_entity(entity_name),
        collection_name=collection_name,
        condition=_check_condition(match[4], function_name),
        field_name=match[2].lower(),
        order_field_name=match[3].lower(),
        descending=function_name == "MAX_BY",
    )


def _split_path(path: str, function_name: str) -> Tuple[str, str]:
    """e.g. `order__tags` -> `order`, `tags`."""
    entity_name, separator, collection_name = path.rpartition(DUNDER)
    if not (entity_name and separator and collection_name):
        raise InvalidExistsException(
            f"{function_name}({path}) needs the entity that has the rows, such as `order__tags` for the tags of an order."
        )
    return entity_name, collection_name


def _check_condition(condition: Optional[str], function_name: str) -> Optional[str]:
    """Return the text after `WHERE` without the spaces around it."""
    if condition is None:
        return None
    if not condition.strip():
        raise InvalidExistsException(f"{function_name}(... WHERE) needs a condition after WHERE.")
    for token in _TOKEN.finditer(condition):
        if token.lastgroup == "braces_open":
            raise InvalidExistsException(
                f"Write the fields in {function_name} by their name, without braces: {function_name}(... WHERE tag_name = "
                f"'gift'). Conditions on anything else go outside of {function_name}."
            )
        if token.lastgroup == "exists" or token.lastgroup == "max_by":
            raise InvalidExistsException(
                f"{function_name}(... WHERE{condition}) can't have another EXISTS or MAX_BY in the condition. Define a "
                f"dimension with it in the other semantic model, and use its name."
            )
        if token.lastgroup == "comment":
            raise InvalidExistsException(
                f"{function_name}(... WHERE{condition}) can't have a comment in the condition."
            )
    return condition.strip()
