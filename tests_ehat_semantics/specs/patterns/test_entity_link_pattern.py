from __future__ import annotations

import logging
from dataclasses import asdict
from typing import Sequence

import pytest
from ehat_semantics.specs.dimension_spec import DimensionSpec
from ehat_semantics.specs.entity_spec import EntitySpec
from ehat_semantics.specs.group_by_metric_spec import GroupByMetricSpec
from ehat_semantics.specs.instance_spec import LinkableInstanceSpec
from ehat_semantics.specs.patterns.entity_link_pattern import (
    EntityLinkPattern,
    ParameterSetField,
    SpecPatternParameterSet,
)
from ehat_semantics.specs.time_dimension_spec import TimeDimensionSpec
from ehat_semantics.test_helpers.metric_time_dimension import MTD_SPEC_MONTH, MTD_SPEC_WEEK, MTD_SPEC_YEAR

from ehat_semantic_interfaces.naming.keywords import METRIC_TIME_ELEMENT_NAME
from ehat_semantic_interfaces.references import EntityReference
from ehat_semantic_interfaces.type_enums import TimeGranularity
from ehat_semantic_interfaces.type_enums.date_part import DatePart

logger = logging.getLogger(__name__)


@pytest.fixture(scope="session")
def specs() -> Sequence[LinkableInstanceSpec]:  # noqa: D103
    return (
        # Time dimensions
        MTD_SPEC_WEEK,
        MTD_SPEC_MONTH,
        MTD_SPEC_YEAR,
        TimeDimensionSpec(
            element_name="creation_time",
            entity_links=(EntityReference("booking"), EntityReference("listing")),
            date_part=DatePart.YEAR,
        ),
        # Dimensions
        DimensionSpec(
            element_name="country",
            entity_links=(
                EntityReference(element_name="listing"),
                EntityReference(element_name="user"),
            ),
        ),
        DimensionSpec(element_name="is_instant", entity_links=(EntityReference(element_name="booking"),)),
        # Entities
        EntitySpec(
            element_name="listing",
            entity_links=(EntityReference(element_name="booking"),),
        ),
        EntitySpec(
            element_name="host",
            entity_links=(EntityReference(element_name="booking"),),
        ),
        # Group by metrics
        GroupByMetricSpec(
            element_name="bookings",
            entity_links=(EntityReference(element_name="listing"),),
            metric_subquery_entity_links=(EntityReference(element_name="listing"),),
        ),
    )


def test_valid_parameter_fields() -> None:
    """Tests that ParameterSetField.value maps to a valid field in SpecPatternParameterSet."""
    parameter_set = SpecPatternParameterSet.from_parameters(fields_to_compare=())
    parameter_set_dict = set(asdict(parameter_set).keys())
    for spec_field in ParameterSetField:
        assert spec_field.value in parameter_set_dict, f"{spec_field} is not a valid field for {parameter_set}"


def test_dimension_match(specs: Sequence[LinkableInstanceSpec]) -> None:  # noqa: D103
    pattern = EntityLinkPattern(
        SpecPatternParameterSet.from_parameters(
            element_name="is_instant",
            entity_links=(EntityReference(element_name="booking"),),
            fields_to_compare=(
                ParameterSetField.ELEMENT_NAME,
                ParameterSetField.ENTITY_LINKS,
            ),
        )
    )

    assert tuple(pattern.match(specs)) == (
        DimensionSpec(element_name="is_instant", entity_links=(EntityReference(element_name="booking"),)),
    )


def test_entity_match(specs: Sequence[LinkableInstanceSpec]) -> None:  # noqa: D103
    pattern = EntityLinkPattern(
        SpecPatternParameterSet.from_parameters(
            element_name="listing",
            entity_links=(EntityReference(element_name="booking"),),
            fields_to_compare=(
                ParameterSetField.ELEMENT_NAME,
                ParameterSetField.ENTITY_LINKS,
            ),
        )
    )

    assert tuple(pattern.match(specs)) == (
        EntitySpec(element_name="listing", entity_links=(EntityReference(element_name="booking"),)),
    )


def test_group_by_metric_match(specs: Sequence[LinkableInstanceSpec]) -> None:  # noqa: D103
    pattern = EntityLinkPattern(
        SpecPatternParameterSet.from_parameters(
            element_name="bookings",
            entity_links=(EntityReference(element_name="listing"),),
            fields_to_compare=(
                ParameterSetField.ELEMENT_NAME,
                ParameterSetField.ENTITY_LINKS,
            ),
        )
    )

    assert tuple(pattern.match(specs)) == (
        GroupByMetricSpec(
            element_name="bookings",
            entity_links=(EntityReference(element_name="listing"),),
            metric_subquery_entity_links=(EntityReference(element_name="listing"),),
        ),
    )


def test_time_dimension_match(specs: Sequence[LinkableInstanceSpec]) -> None:  # noqa: D103
    pattern = EntityLinkPattern(
        SpecPatternParameterSet.from_parameters(
            element_name=METRIC_TIME_ELEMENT_NAME,
            entity_links=(),
            time_granularity_name=TimeGranularity.WEEK.value,
            fields_to_compare=(
                ParameterSetField.ELEMENT_NAME,
                ParameterSetField.ENTITY_LINKS,
                ParameterSetField.TIME_GRANULARITY,
            ),
        )
    )

    assert tuple(pattern.match(specs)) == (MTD_SPEC_WEEK,)


def test_time_dimension_match_without_grain_specified(specs: Sequence[LinkableInstanceSpec]) -> None:  # noqa: D103
    pattern = EntityLinkPattern(
        SpecPatternParameterSet.from_parameters(
            element_name=METRIC_TIME_ELEMENT_NAME,
            entity_links=(),
            fields_to_compare=(
                ParameterSetField.ELEMENT_NAME,
                ParameterSetField.ENTITY_LINKS,
            ),
        )
    )

    assert tuple(pattern.match(specs)) == (
        MTD_SPEC_WEEK,
        MTD_SPEC_MONTH,
        MTD_SPEC_YEAR,
    )


def test_time_dimension_date_part_mismatch(specs: Sequence[LinkableInstanceSpec]) -> None:
    """Checks that a None for the date_part field does not match to a non-None value."""
    pattern = EntityLinkPattern(
        SpecPatternParameterSet.from_parameters(
            element_name="creation_time",
            fields_to_compare=(
                ParameterSetField.ELEMENT_NAME,
                ParameterSetField.DATE_PART,
            ),
        )
    )

    assert tuple(pattern.match(specs)) == ()


def test_time_dimension_date_part_match(specs: Sequence[LinkableInstanceSpec]) -> None:
    """Checks that a correct date_part field produces a match."""
    pattern = EntityLinkPattern(
        SpecPatternParameterSet.from_parameters(
            element_name="creation_time",
            date_part=DatePart.YEAR,
            fields_to_compare=(
                ParameterSetField.ELEMENT_NAME,
                ParameterSetField.DATE_PART,
            ),
        )
    )

    assert tuple(pattern.match(specs)) == (
        TimeDimensionSpec(
            element_name="creation_time",
            entity_links=(EntityReference("booking"), EntityReference("listing")),
            date_part=DatePart.YEAR,
        ),
    )


def test_multiple_paths() -> None:
    """The end of a longer name only matches one if the name isn't there itself, and the shortest one isn't preferred."""
    customer_country, order_customer_country, sale_order_customer_country = (
        DimensionSpec(element_name="country", entity_links=tuple(EntityReference(name) for name in entity_names))
        for entity_names in (("customer",), ("order", "customer"), ("sale", "order", "customer"))
    )
    # This is for another element, so it doesn't have an influence.
    customer_name = DimensionSpec(element_name="customer_name", entity_links=(EntityReference("customer"),))
    pattern = EntityLinkPattern(
        SpecPatternParameterSet.from_parameters(
            element_name="country",
            entity_links=(EntityReference("customer"),),
            fields_to_compare=(ParameterSetField.ELEMENT_NAME, ParameterSetField.ENTITY_LINKS),
        )
    )
    longer_names = (order_customer_country, sale_order_customer_country)
    assert tuple(pattern.match((customer_name,) + longer_names)) == longer_names
    assert tuple(pattern.match((customer_name, customer_country) + longer_names)) == (customer_country,)
    assert (
        tuple(pattern.match_any_meaning((customer_name, customer_country) + longer_names, {}))
        == (customer_country,) + longer_names
    )
