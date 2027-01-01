from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Mapping, Optional, Sequence, Tuple

from ehat_semantic_interfaces.naming.keywords import DUNDER
from ehat_semantic_interfaces.references import (
    DimensionReference,
    EntityReference,
    LinkableElementReference,
    MetricReference,
    TimeDimensionReference,
)
from ehat_semantic_interfaces.type_enums.date_part import DatePart

# The parts of a condition, to compare two of them. e.g. `Weight>2` -> `Weight`, `>`, `2`. The first group has those where upper
# and lower case differ: texts, quoted names, and names after a colon or a dot, such as `Key` in `payload:Key`. The type in
# `weight::INT` and the exponent in `1.5E3` aren't names.
_CONDITION_PART = re.compile(r"""('(?:[^']|'')*'|"[^"]*"|`[^`]*`|(?<!:):\s*\w+|\.\s*[^\W\d]\w*)|\w+|\S""")


@dataclass(frozen=True)
class DimensionCallParameterSet:
    """When 'Dimension(...)' is used in a Jinja template, the parameters to that call."""

    entity_path: Tuple[EntityReference, ...]
    dimension_reference: DimensionReference
    descending: Optional[bool] = None
    # TODO: MFS Jinja allows grain and date part in Dimension(...). Should we allow them here, too, for consistency?


@dataclass(frozen=True)
class TimeDimensionCallParameterSet:
    """When 'TimeDimension(...)' is used in the Jinja template, the parameters to that call."""

    entity_path: Tuple[EntityReference, ...]
    time_dimension_reference: TimeDimensionReference
    time_granularity_name: Optional[str] = None
    date_part: Optional[DatePart] = None
    descending: Optional[bool] = None


@dataclass(frozen=True)
class EntityCallParameterSet:
    """When 'Entity(...)' is used in the Jinja template, the parameters to that call."""

    entity_path: Tuple[EntityReference, ...]
    entity_reference: EntityReference
    descending: Optional[bool] = None


@dataclass(frozen=True)
class MetricCallParameterSet:
    """When 'Metric(...)' is used in the Jinja template of the where filter, the parameters to that call."""

    metric_reference: MetricReference
    group_by: Tuple[LinkableElementReference, ...] = ()
    descending: Optional[bool] = None


@dataclass(frozen=True)
class ExistsCallParameterSet:
    """When `EXISTS(order__tags WHERE weight > 2)` is used in a where filter, the parts of it.

    This is not a Jinja object, and it's true if the order has at least one tag that meets the condition.
    """

    # The entity that has the rows, e.g. `order`.
    entity: EntityCallParameterSet
    # The name of the rows as seen from the entity, e.g. `tags`.
    collection_name: str
    # The SQL after `WHERE`, e.g. `weight > 2`.
    condition: Optional[str] = None

    @property
    def path(self) -> str:
        """The name of the rows in a query, e.g. `order__tags`."""
        entity_names = (*self.entity.entity_path, self.entity.entity_reference)
        return DUNDER.join((*(entity.element_name for entity in entity_names), self.collection_name))

    @property
    def text(self) -> str:
        """The call as written in a query."""
        return f"EXISTS({self.path}" + (f" WHERE {self.condition})" if self.condition is not None else ")")

    @property
    def condition_key(self) -> Tuple[str, ...]:
        """The same for the same condition. Spaces, and upper and lower case in SQL words, don't matter."""
        return tuple(
            part[0] if part[1] is not None else part[0].lower()
            for part in _CONDITION_PART.finditer(self.condition or "")
        )


@dataclass(frozen=True)
class EachCallParameterSet:
    """When a query is grouped by `EACH(order__tags.tag_name WHERE weight > 2)`, the parts of it."""

    # The rows to use, e.g. `order__tags` and `weight > 2`. An order without such a row is in the NULL group.
    rows: ExistsCallParameterSet
    # The field that has the groups, e.g. `tag_name`.
    field_name: str

    @property
    def column_name(self) -> str:
        """The column in the result, e.g. `each_order__tags__tag_name`. See also `get_column_names`.

        The prefix keeps it apart from the names that other items in a group-by can have.
        """
        return DUNDER.join((f"each_{self.rows.path}", self.field_name))

    @property
    def text(self) -> str:
        """The call as written in a query."""
        condition = self.rows.condition
        return f"EACH({self.rows.path}.{self.field_name}" + (f" WHERE {condition})" if condition is not None else ")")

    @property
    def comparison_key(self) -> Tuple[str, ...]:
        """The same for calls with the same field and the same rows."""
        return (self.rows.path, self.field_name, *self.rows.condition_key)

    @staticmethod
    def get_column_names(group_by_calls: Sequence[EachCallParameterSet]) -> Mapping[Tuple[str, ...], str]:
        """Return the columns of all calls in a group-by, by their `comparison_key`.

        If a field is used with two conditions, the second one is e.g. `each_order__tags__tag_name__2`. No field has this name,
        as names start with a letter.
        """
        key_to_name: dict[Tuple[str, ...], str] = {}
        name_to_count: Counter[str] = Counter()
        for call in group_by_calls:
            if call.comparison_key not in key_to_name:
                name = call.column_name
                name_to_count[name] += 1
                count = name_to_count[name]
                key_to_name[call.comparison_key] = name if count == 1 else DUNDER.join((name, str(count)))
        return key_to_name

    def find_for_order_by(self, group_by_calls: Sequence[EachCallParameterSet]) -> Optional[EachCallParameterSet]:
        """Return the group-by item that this item of an order-by is for, or `None`.

        The condition can be left out if this is clear. Raises an `InvalidExistsException` if it isn't.
        """
        key_to_call = {call.comparison_key: call for call in group_by_calls}
        if self.comparison_key in key_to_call or self.rows.condition is not None:
            return key_to_call.get(self.comparison_key)
        calls = tuple(
            call
            for call in key_to_call.values()
            if call.field_name == self.field_name and call.rows.path == self.rows.path
        )
        if len(calls) > 1:
            raise InvalidExistsException(
                f"{self.text} in the order-by isn't clear. Write one of: {', '.join(call.text for call in calls)}."
            )
        return calls[0] if len(calls) == 1 else None


@dataclass(frozen=True)
class JinjaCallParameterSets:
    """The calls for metric items made in the Jinja template of the where filter."""

    dimension_call_parameter_sets: Tuple[DimensionCallParameterSet, ...] = ()
    time_dimension_call_parameter_sets: Tuple[TimeDimensionCallParameterSet, ...] = ()
    entity_call_parameter_sets: Tuple[EntityCallParameterSet, ...] = ()
    metric_call_parameter_sets: Tuple[MetricCallParameterSet, ...] = ()
    exists_call_parameter_sets: Tuple[ExistsCallParameterSet, ...] = ()


class ParseJinjaObjectException(Exception):  # noqa: D101
    pass


class InvalidExistsException(ParseJinjaObjectException):
    """An `EXISTS` in a filter or an `EACH` in a group-by can't be used as written. The message says what to change."""
