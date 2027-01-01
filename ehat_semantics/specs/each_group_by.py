from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Tuple

from ehat_semantics.specs.dimension_spec import DimensionSpec
from ehat_semantics.specs.spec_set import InstanceSpecSet
from ehat_semantics.specs.where_filter.exists_match import ExistsMatch

from ehat_semantic_interfaces.dataclass_serialization import SerializableDataclass

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EachGroupBy(SerializableDataclass):
    """An `EACH(order__tags.tag_name WHERE weight > 2)` in the group-by of a query.

    The row for a tag has the orders with `EXISTS(order__tags WHERE tag_name = <the tag> AND weight > 2)`, so an order can
    be in many rows, but only once in each. Orders that are in no other row are in the row with NULL.

    If the group-by has other fields of the same rows, such as `EACH(order__tags.color WHERE weight > 2)`, they're in the same
    object, and a group is a tag name and a color of the same tag. All other `EACH` in a query are independent of this one.
    """

    # The columns in the result, e.g. `each_order__tags__tag_name`. No model has an element with this name.
    specs: Tuple[DimensionSpec, ...]
    # The fields that have the groups, in the same order, by their name in `rows.fields`. e.g. `tag_name`.
    field_names: Tuple[str, ...]
    # The rows of the collection to use. The fields include the ones above.
    rows: ExistsMatch

    def with_fields_of(self, other: EachGroupBy) -> EachGroupBy:
        """Add the fields of another one that uses the same rows."""
        return EachGroupBy(
            specs=(*self.specs, *other.specs),
            field_names=(*self.field_names, *other.field_names),
            rows=replace(self.rows, fields=tuple(dict.fromkeys((*self.rows.fields, *other.rows.fields)))),
        )

    @staticmethod
    def replace_with_row_entities(each_group_bys: Sequence[EachGroupBy], specs: InstanceSpecSet) -> InstanceSpecSet:
        """Return what's needed before the groups are joined. To join them, the entities have to be there instead."""
        for each in each_group_bys:
            if set(each.specs).isdisjoint(specs.dimension_specs):
                continue
            specs = replace(
                specs,
                dimension_specs=tuple(spec for spec in specs.dimension_specs if spec not in each.specs),
                entity_specs=(*specs.entity_specs, each.rows.row_entity),
            ).dedupe()
        return specs
