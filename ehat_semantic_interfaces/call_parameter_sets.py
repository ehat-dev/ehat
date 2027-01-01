from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from typing_extensions import override

from ehat_semantic_interfaces.naming.keywords import DUNDER
from ehat_semantic_interfaces.references import (
    DimensionReference,
    EntityReference,
    LinkableElementReference,
    MetricReference,
    TimeDimensionReference,
)
from ehat_semantic_interfaces.type_enums.date_part import DatePart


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
    def function_name(self) -> str:  # noqa: D102
        return "EXISTS"

    @property
    def sql(self) -> str:
        """The call as it's written in SQL."""
        return f"{self.function_name}({self.path}{self._where_sql})"

    @property
    def _where_sql(self) -> str:
        return f" WHERE {self.condition}" if self.condition is not None else ""

    @property
    def as_max_by_call(self) -> Optional[MaxByCallParameterSet]:  # noqa: D102
        return None


@dataclass(frozen=True, kw_only=True)
class MaxByCallParameterSet(ExistsCallParameterSet):
    """When `MAX_BY(order__shipments.status, shipped_at WHERE weight > 2)` is in a dimension, the parts of it.

    The rows and the condition are the same as in an `EXISTS`. This is the field of one of those rows.
    """

    # e.g. `status`
    field_name: str
    # The row with the highest value of this field is used, e.g. `shipped_at`. For `MIN_BY`, it's the lowest one.
    order_field_name: str
    descending: bool

    @property
    @override
    def function_name(self) -> str:
        return "MAX_BY" if self.descending else "MIN_BY"

    @property
    @override
    def sql(self) -> str:
        return f"{self.function_name}({self.path}.{self.field_name}, {self.order_field_name}{self._where_sql})"

    @property
    @override
    def as_max_by_call(self) -> Optional[MaxByCallParameterSet]:
        return self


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
    """An `EXISTS` or `MAX_BY` can't be used as written. The message says what to change."""
