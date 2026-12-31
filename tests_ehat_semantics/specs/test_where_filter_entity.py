from __future__ import annotations

import pytest
from ehat_semantics.errors.error_classes import InvalidQuerySyntax
from ehat_semantics.query.group_by_item.filter_spec_resolution.filter_spec_lookup import (
    FilterSpecResolutionLookUp,
)
from ehat_semantics.specs.column_assoc import ColumnAssociationResolver
from ehat_semantics.specs.rendered_spec_tracker import RenderedSpecTracker
from ehat_semantics.specs.where_filter.where_filter_entity import WhereFilterEntity

from tests_ehat_semantics.specs.conftest import EXAMPLE_FILTER_LOCATION


def test_descending_cannot_be_set(  # noqa
    column_association_resolver: ColumnAssociationResolver,
) -> None:
    with pytest.raises(InvalidQuerySyntax):
        WhereFilterEntity(
            column_association_resolver=column_association_resolver,
            resolved_spec_lookup=FilterSpecResolutionLookUp.empty_instance(),
            where_filter_location=EXAMPLE_FILTER_LOCATION,
            rendered_spec_tracker=RenderedSpecTracker(),
            element_name="customer",
            entity_links=(),
        ).descending(True)
