from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from functools import cached_property
from typing import Optional, Sequence, Tuple

from ehat_semantics.model.semantics.collection_lookup import CollectionField
from ehat_semantics.specs.entity_spec import EntitySpec

from ehat_semantic_interfaces.dataclass_serialization import SerializableDataclass
from ehat_semantic_interfaces.references import EntityReference, SemanticModelReference

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExistsMatch(SerializableDataclass):
    """An `EXISTS(order__tags WHERE weight > 2)` in a filter. A lookup of a dimension uses the same rows.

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
        return f"exists_{hashlib.sha256(repr(self).encode()).hexdigest()[:12]}"

    @cached_property
    def model_references(self) -> Sequence[SemanticModelReference]:
        """The models that are read to find the rows."""
        return tuple(dict.fromkeys((self.model_reference, *(field.model_reference for field in self.fields))))


@dataclass(frozen=True)
class PickedField:
    """The `field`, and the `max_by` or `min_by` of a lookup."""

    # e.g. `status`
    value_field: CollectionField
    # The first row by this field is used, e.g. `shipped_at`. Rows without a value are last.
    order_field: CollectionField
    # True for `max_by`, and false for `min_by`.
    descending: bool
    # These identify a row, so they decide if there's a tie.
    key_references: Tuple[EntityReference, ...]


@dataclass(frozen=True)
class LookupMatch:
    """A lookup of a dimension, e.g. `{name: has_gift, exists: order__tags, where: "tag_name = 'gift'"}`."""

    name: str
    # The rows to use. It has all fields that are read, also those in `picked_field`.
    rows: ExistsMatch
    # If it isn't set, the value is whether there is such a row.
    picked_field: Optional[PickedField]
