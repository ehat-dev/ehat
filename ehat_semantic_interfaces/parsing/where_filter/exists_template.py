from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from ehat_semantic_interfaces.call_parameter_sets import (
    EachCallParameterSet,
    ExistsCallParameterSet,
    InvalidExistsException,
)
from ehat_semantic_interfaces.naming.keywords import DUNDER
from ehat_semantic_interfaces.parsing.where_filter.parameter_set_factory import ParameterSetFactory

logger = logging.getLogger(__name__)

# The start of what ehat reads between the parentheses, e.g. `order__tags` or `order__tags WHERE weight > 2`. Anything else is
# SQL for the warehouse, e.g. `SELECT 1 FROM tags`, `FROM tags` in DuckDB, or `tags, tag -> tag = 'gift'` in Databricks.
_EXISTS_BODY_START = r"\s*(?!(?:SELECT|WITH|VALUES|TABLE|FROM|CASE)\b)[A-Za-z_]\w*\b"
# Also if there's a comment before the comma.
_EXISTS_BODY_START += r"(?!(?:\s|--[^\n]*\n|/\*[\s\S]*?\*/)*[,.(:\[|])"
_EXISTS_START = re.compile(rf"\bEXISTS\s*\({_EXISTS_BODY_START}", re.IGNORECASE)

# The parts of a template that matter to find the end of an `EXISTS`. Parentheses in text, quoted names and comments don't
# count, e.g. in `EXISTS(order__tags WHERE tag_name = ':)')`. A function in a schema, e.g. `utils.exists(tags)`, is SQL for the
# warehouse.
_TOKEN = re.compile(
    r"""
    (?P<text>'(?:[^']|'')*'|\$\$.*?\$\$)
    | (?P<name>"[^"]*"|`[^`]*`)
    | (?P<comment>--[^\n]*|/\*.*?\*/|\{\#.*?\#\})
    | (?P<braces_open>\{[{%])
    | (?P<braces_close>[}%]\})
    | (?P<exists>(?<!\.)\bEXISTS\s*\()
    | (?P<open>\()
    | (?P<close>\))
    | (?P<unclosed_quote>['"`])
    """,
    re.IGNORECASE | re.VERBOSE | re.DOTALL,
)

# The text between the parentheses, e.g. `order__tags WHERE tag_name = 'gift'` -> `order__tags`, ` tag_name = 'gift'`.
_EXISTS_BODY = re.compile(r"\s*([A-Za-z_]\w*)\s*(?:\bWHERE\b(.*))?", re.IGNORECASE | re.DOTALL)

# The same for a group-by, e.g. `EACH(` and `order__tags.tag_name WHERE weight > 2` -> `order__tags`, `tag_name`,
# ` weight > 2`.
_EACH_START = re.compile(r"\s*EACH\s*\(", re.IGNORECASE)
_EACH_BODY = re.compile(r"\s*([A-Za-z_]\w*)\s*\.\s*([A-Za-z_]\w*)\s*(?:\bWHERE\b(.*))?", re.IGNORECASE | re.DOTALL)


@dataclass(frozen=True)
class ExistsTemplate:
    """The SQL template of a filter, split at each `EXISTS(order__tags WHERE ...)`.

    `EXISTS (SELECT ...)` is SQL for the warehouse, so it's left in the text.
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
        """Parse a template. Raises `InvalidExistsException` if the use of `EXISTS` isn't valid."""
        # Other filters aren't parsed, so they can have any SQL.
        if _EXISTS_START.search(where_sql_template) is None:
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
            elif token.lastgroup == "exists":
                body_end = _find_closing_parenthesis(where_sql_template, position)
                call = _parse_body(where_sql_template[position:body_end])
                position = body_end + 1
                if call is None:
                    continue
                if in_braces:
                    raise InvalidExistsException(
                        "EXISTS isn't in braces. Write EXISTS(order__tags WHERE ...) instead of "
                        "{{ EXISTS(order__tags WHERE ...) }}."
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
            "Can't find the end of a text in EXISTS or EACH. Write a quote in a text as two quotes: 'it''s'. A text can't "
            "end with a single backslash."
        )


def _find_closing_parenthesis(where_sql_template: str, position: int) -> int:
    open_count = 1
    for token in _TOKEN.finditer(where_sql_template, position):
        _check_quotes(token)
        if token.lastgroup == "open" or token.lastgroup == "exists":
            open_count += 1
        elif token.lastgroup == "close":
            open_count -= 1
            if open_count == 0:
                return token.start()
    raise InvalidExistsException("An EXISTS( or EACH( has no closing parenthesis.")


def _parse_body(body: str) -> Optional[ExistsCallParameterSet]:
    """Parse what's between the parentheses. Returns `None` if it's SQL for the warehouse."""
    if re.match(_EXISTS_BODY_START, body, re.IGNORECASE) is None:
        return None
    match = _EXISTS_BODY.fullmatch(body)
    if match is None:
        raise InvalidExistsException(
            f"Can't read EXISTS({body}). Write EXISTS(order__tags) or EXISTS(order__tags WHERE tag_name = 'gift')."
        )

    path, condition = match[1].lower(), match[2]
    return _create_call("EXISTS", f"EXISTS({path}", path, condition)


def parse_each(group_by_item: str) -> Optional[EachCallParameterSet]:
    """Parse e.g. `EACH(order__tags.tag_name WHERE weight > 2)`. Returns `None` if the item is something else."""
    start = _EACH_START.match(group_by_item)
    if start is None:
        for exists_call in ExistsTemplate.parse(group_by_item).calls:
            raise InvalidExistsException(
                f"EXISTS is for a filter. In a group-by, write EACH({exists_call.path}. ...) with a field of "
                f"`{exists_call.path}`."
            )
        return None
    body_end = _find_closing_parenthesis(group_by_item, start.end())
    match = _EACH_BODY.fullmatch(group_by_item[start.end() : body_end])
    if match is None or group_by_item[body_end + 1 :].strip():
        raise InvalidExistsException(
            f"Can't read {group_by_item.strip()}. Write EACH(order__tags.tag_name), or "
            f"EACH(order__tags.tag_name WHERE weight > 2)."
        )
    path, field_name, condition = match[1].lower(), match[2].lower(), match[3]
    return EachCallParameterSet(
        rows=_create_call("EACH", f"EACH({path}.{field_name}", path, condition), field_name=field_name
    )


def create_rows_call(
    path: str, condition: Optional[str], path_text: str, condition_text: str, keyword: str
) -> ExistsCallParameterSet:
    """Check the names and the condition for the rows, e.g. `order__tags` and `weight > 2`.

    Args:
        path: The name of the rows.
        condition: The SQL for the rows to use.
        path_text: What was written for the rows, e.g. `EXISTS(order__tags)`. This is for the messages, like the next ones.
        condition_text: What was written for the condition, e.g. `EXISTS(order__tags WHERE ...)`.
        keyword: What the condition is in, e.g. `EXISTS`.
    """
    entity_name, separator, collection_name = path.rpartition(DUNDER)
    if not (entity_name and separator and collection_name):
        raise InvalidExistsException(
            f"{path_text} needs the entity that has the rows, such as `order__tags` for the tags of an order."
        )
    if condition is not None:
        if not condition.strip():
            raise InvalidExistsException(f"{condition_text} needs a condition after WHERE.")
        for token in _TOKEN.finditer(condition):
            if token.lastgroup == "braces_open":
                raise InvalidExistsException(
                    f"Write the fields of `{path}` in {keyword} by their name, without braces, such as "
                    f"`tag_name = 'gift'`. Conditions on anything else go outside of {keyword}."
                )
            if token.lastgroup == "exists":
                raise InvalidExistsException(f"{condition_text} can't have another EXISTS in the condition.")
            if token.lastgroup == "comment":
                raise InvalidExistsException(f"{condition_text} can't have a comment in the condition.")

    return ExistsCallParameterSet(
        entity=ParameterSetFactory.create_entity(entity_name),
        collection_name=collection_name,
        condition=condition.strip() if condition is not None else None,
    )


def _create_call(keyword: str, start: str, path: str, condition: Optional[str]) -> ExistsCallParameterSet:
    """Create the call for SQL that starts with e.g. `EXISTS(order__tags`."""
    return create_rows_call(
        path=path,
        condition=condition,
        path_text=f"{start})",
        condition_text=f"{start} WHERE ...)",
        keyword=keyword,
    )
