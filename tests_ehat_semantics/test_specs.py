from __future__ import annotations

from typing import Sequence

import pytest
from ehat_semantics.specs.dimension_spec import DimensionSpec
from ehat_semantics.specs.entity_spec import EntitySpec
from ehat_semantics.specs.group_by_metric_spec import GroupByMetricSpec
from ehat_semantics.specs.instance_spec import InstanceSpec, LinkableInstanceSpec
from ehat_semantics.specs.metric_spec import MetricSpec
from ehat_semantics.specs.simple_metric_input_spec import SimpleMetricInputSpec
from ehat_semantics.specs.spec_set import InstanceSpecSet
from ehat_semantics.specs.time_dimension_spec import TimeDimensionSpec
from ehat_semantics.time.granularity import ExpandedTimeGranularity

from ehat_semantic_interfaces.references import EntityReference, MetricReference
from ehat_semantic_interfaces.type_enums.time_granularity import TimeGranularity


@pytest.fixture
def dimension_spec() -> DimensionSpec:  # noqa: D103
    return DimensionSpec(
        element_name="platform",
        entity_links=(
            EntityReference(element_name="user_id"),
            EntityReference(element_name="device_id"),
        ),
    )


@pytest.fixture
def time_dimension_spec() -> TimeDimensionSpec:  # noqa: D103
    return TimeDimensionSpec(
        element_name="signup_ts",
        entity_links=(EntityReference(element_name="user_id"),),
        time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.DAY),
    )


@pytest.fixture
def entity_spec() -> EntitySpec:  # noqa: D103
    return EntitySpec(
        element_name="user_id",
        entity_links=(EntityReference(element_name="listing_id"),),
    )


def test_merge_specs(dimension_spec: DimensionSpec, entity_spec: EntitySpec) -> None:
    """Tests InstanceSpec.merge()."""
    assert InstanceSpec.merge([dimension_spec], [entity_spec]) == [dimension_spec, entity_spec]


def test_dimension_without_first_entity_link(dimension_spec: DimensionSpec) -> None:  # noqa: D103
    assert dimension_spec.without_first_entity_link == DimensionSpec(
        element_name="platform", entity_links=(EntityReference(element_name="device_id"),)
    )


def test_dimension_without_entity_links(dimension_spec: DimensionSpec) -> None:  # noqa: D103
    assert dimension_spec.without_entity_links == DimensionSpec(element_name="platform", entity_links=())


def test_time_dimension_without_first_entity_link(time_dimension_spec: TimeDimensionSpec) -> None:  # noqa: D103
    assert time_dimension_spec.without_first_entity_link == TimeDimensionSpec(
        element_name="signup_ts",
        entity_links=(),
        time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.DAY),
    )


def test_time_dimension_without_entity_links(time_dimension_spec: TimeDimensionSpec) -> None:  # noqa: D103
    assert time_dimension_spec.without_entity_links == TimeDimensionSpec(
        element_name="signup_ts",
        entity_links=(),
        time_granularity=time_dimension_spec.time_granularity,
    )


def test_entity_without_first_entity_link(entity_spec: EntitySpec) -> None:  # noqa: D103
    assert entity_spec.without_first_entity_link == EntitySpec(
        element_name="user_id",
        entity_links=(),
    )


def test_entity_without_entity_links(entity_spec: EntitySpec) -> None:  # noqa: D103
    assert entity_spec.without_entity_links == EntitySpec(
        element_name="user_id",
        entity_links=(),
    )


def test_merge_linkable_specs(dimension_spec: DimensionSpec, entity_spec: EntitySpec) -> None:  # noqa: D103
    linkable_specs: Sequence[LinkableInstanceSpec] = [dimension_spec, entity_spec]

    assert LinkableInstanceSpec.merge_linkable_specs([dimension_spec], [entity_spec]) == linkable_specs


def test_dunder_name() -> None:  # noqa: D103
    assert (
        DimensionSpec(element_name="country", entity_links=(EntityReference("listing_id"),)).dunder_name
        == "listing_id__country"
    )


def test_merge_spec_set() -> None:  # noqa: D103
    spec_set1 = InstanceSpecSet(metric_specs=(MetricSpec.create(element_name="bookings"),))
    spec_set2 = InstanceSpecSet(
        dimension_specs=(DimensionSpec(element_name="is_instant", entity_links=(EntityReference("booking"),)),)
    )

    assert spec_set1.merge(spec_set2) == InstanceSpecSet(
        metric_specs=(MetricSpec.create(element_name="bookings"),),
        dimension_specs=(DimensionSpec(element_name="is_instant", entity_links=(EntityReference("booking"),)),),
    )


@pytest.fixture
def spec_set() -> InstanceSpecSet:  # noqa: D103
    return InstanceSpecSet(
        metric_specs=(MetricSpec.create(element_name="bookings"),),
        simple_metric_input_specs=(
            SimpleMetricInputSpec(
                element_name="bookings",
            ),
        ),
        dimension_specs=(DimensionSpec(element_name="is_instant", entity_links=(EntityReference("booking"),)),),
        time_dimension_specs=(
            TimeDimensionSpec(
                element_name="ds",
                entity_links=(),
                time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.DAY),
            ),
        ),
        entity_specs=(
            EntitySpec(
                element_name="user_id",
                entity_links=(EntityReference(element_name="listing_id"),),
            ),
        ),
        group_by_metric_specs=(
            GroupByMetricSpec(
                element_name="bookings",
                entity_links=(EntityReference(element_name="listing_id"),),
                metric_subquery_entity_links=(EntityReference(element_name="listing_id"),),
            ),
        ),
    )


def test_spec_set_linkable_specs(spec_set: InstanceSpecSet) -> None:  # noqa: D103
    assert set(spec_set.linkable_specs) == {
        DimensionSpec(element_name="is_instant", entity_links=(EntityReference("booking"),)),
        TimeDimensionSpec(
            element_name="ds",
            entity_links=(),
            time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.DAY),
        ),
        EntitySpec(
            element_name="user_id",
            entity_links=(EntityReference(element_name="listing_id"),),
        ),
        GroupByMetricSpec(
            element_name="bookings",
            entity_links=(EntityReference(element_name="listing_id"),),
            metric_subquery_entity_links=(EntityReference(element_name="listing_id"),),
        ),
    }


def test_spec_set_all_specs(spec_set: InstanceSpecSet) -> None:  # noqa: D103
    assert set(spec_set.all_specs) == {
        MetricSpec.create(element_name="bookings"),
        SimpleMetricInputSpec(
            element_name="bookings",
        ),
        DimensionSpec(element_name="is_instant", entity_links=(EntityReference("booking"),)),
        TimeDimensionSpec(
            element_name="ds",
            entity_links=(),
            time_granularity=ExpandedTimeGranularity.from_time_granularity(TimeGranularity.DAY),
        ),
        EntitySpec(
            element_name="user_id",
            entity_links=(EntityReference(element_name="listing_id"),),
        ),
        GroupByMetricSpec(
            element_name="bookings",
            entity_links=(EntityReference(element_name="listing_id"),),
            metric_subquery_entity_links=(EntityReference(element_name="listing_id"),),
        ),
    }


def test_entity_from_reference() -> None:
    """Check that from_reference() and direct EntitySpec construction are equivalent."""
    entity_reference = EntityReference("user_id")
    entity_spec = EntitySpec(element_name="user_id", entity_links=())

    assert EntitySpec.create_from_reference(entity_reference) == entity_spec
    assert EntitySpec.create_from_element_name("user_id") == entity_spec


def test_metric_spec_copies_keep_time_dimension() -> None:
    """A copy without the time dimension would silently report the metric by its default date."""
    metric_spec = MetricSpec.create(
        element_name="revenue",
        alias="shipped_revenue",
        offset_to_grain=TimeGranularity.MONTH,
        time_dimension="shipped_at",
    )
    copies = (
        metric_spec.with_alias("other"),
        metric_spec.without_offset(),
        metric_spec.without_filter_specs(),
        metric_spec.with_where_filter_specs(()),
        MetricSpec.from_reference(metric_spec.reference),
    )
    assert [copy.time_dimension for copy in copies] == ["shipped_at"] * len(copies)
    assert metric_spec.metric_modifier.time_dimension == "shipped_at"
    assert metric_spec.reference.input_reference("refunds").time_dimension == "shipped_at"


def test_metric_reference_order_includes_time_dimension() -> None:
    """All comparisons use the same order. The one without a time dimension is first."""
    ordered_references = (
        MetricReference("refunds", time_dimension="shipped_at"),
        MetricReference("revenue"),
        MetricReference("revenue", time_dimension="refunded_at"),
        MetricReference("revenue", time_dimension="shipped_at"),
    )
    for i, left in enumerate(ordered_references):
        for j, right in enumerate(ordered_references):
            assert (left < right, left <= right, left > right, left >= right) == (i < j, i <= j, i > j, i >= j), (
                left,
                right,
            )
