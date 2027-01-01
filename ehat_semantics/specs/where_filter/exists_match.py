from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from functools import cached_property
from typing import Optional, Sequence, Tuple

from ehat_semantics.model.semantics.collection_lookup import CollectionField
from ehat_semantics.specs.entity_spec import EntitySpec
from typing_extensions import override

from ehat_semantic_interfaces.dataclass_serialization import SerializableDataclass
from ehat_semantic_interfaces.references import EntityReference, SemanticModelReference

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExistsMatch(SerializableDataclass):
    """An `EXISTS(order__tags WHERE weight > 2)` in a filter.

    The SQL of the filter has a column in its place, which is true if there's a row that meets the condition, and false
    otherwise. It's never NULL.
    """

    # The entity in the rows to filter, e.g. `order`.
    row_entity: EntitySpec
    # The model of the collection, and the entity in it that has to be the same.
    model_reference: SemanticModelReference
    entity_reference: EntityReference
    # The fields that are used in the condition.
    fields: Tuple[CollectionField, ...]
    # Has the fields by their name. Without a condition, any row is a match.
    condition_sql: Optional[str]

    @cached_property
    def column_name(self) -> str:
        """The column in the SQL of the filter.

        Filters are compared by their SQL in some places, so different matches need different names.
        """
        return self._create_column_name("exists")

    def _create_column_name(self, prefix: str) -> str:
        return f"{prefix}_{hashlib.sha256(repr(self).encode()).hexdigest()[:12]}"

    @property
    def dimension_sql(self) -> str:
        """The SQL in the `expr` of a dimension, for a query that joins the column. It's NULL there if there's no match."""
        return f"({self.column_name} IS NOT NULL)"

    @property
    def dimension_sql_without_row(self) -> str:
        """Similar to `dimension_sql`, for a join that finds no row. e.g. for an item without an order."""
        return "FALSE"

    @property
    def as_max_by_match(self) -> Optional[MaxByMatch]:  # noqa: D102
        return None

    @cached_property
    def model_references(self) -> Sequence[SemanticModelReference]:
        """The models that are read to find the rows."""
        return tuple(dict.fromkeys((self.model_reference, *(field.model_reference for field in self.fields))))


@dataclass(frozen=True)
class MaxByMatch(ExistsMatch):
    """A `MAX_BY(order__shipments.status, shipped_at WHERE weight > 2)` in a dimension.

    It's a field of one of the rows that an `EXISTS` with the same condition would find. `fields` has all fields that are
    used, also those below.
    """

    # e.g. `status`
    value_field: CollectionField
    # The first row by this field is used, e.g. `shipped_at`. Rows without a value are last.
    order_field: CollectionField
    # These identify a row, so they decide if there's a tie.
    key_references: Tuple[EntityReference, ...]
    # True for `MAX_BY`, and false for `MIN_BY`.
    descending: bool

    @cached_property
    @override
    def column_name(self) -> str:
        return self._create_column_name("max_by" if self.descending else "min_by")

    @property
    @override
    def dimension_sql(self) -> str:
        return f"({self.column_name})"

    @property
    @override
    def dimension_sql_without_row(self) -> str:
        return "NULL"

    @property
    @override
    def as_max_by_match(self) -> Optional[MaxByMatch]:
        return self
