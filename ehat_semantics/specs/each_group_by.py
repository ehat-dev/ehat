from __future__ import annotations

import logging
from dataclasses import dataclass, replace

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
    """

    # The column in the result, e.g. `each_order__tags__tag_name`. No model has an element with this name.
    spec: DimensionSpec
    # The field that has the groups, by its name in `rows.fields`. e.g. `tag_name`.
    field_name: str
    # The rows of the collection to use. The fields include the one above.
    rows: ExistsMatch

    def replace_with_row_entity(self, specs: InstanceSpecSet) -> InstanceSpecSet:
        """Return what's needed before the groups are joined. To join them, the entity has to be there instead."""
        if self.spec not in specs.dimension_specs:
            return specs
        return replace(
            specs,
            dimension_specs=tuple(spec for spec in specs.dimension_specs if spec != self.spec),
            entity_specs=(*specs.entity_specs, self.rows.row_entity),
        ).dedupe()
