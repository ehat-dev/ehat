from __future__ import annotations

import itertools
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional, Tuple

from ehat_semantics.errors.error_classes import EhatInternalError
from ehat_semantics.filters.time_constraint import TimeRangeConstraint
from ehat_semantics.query.group_by_item.filter_spec_resolution.filter_spec_lookup import (
    FilterSpecResolutionLookUp,
)
from ehat_semantics.specs.dimension_spec import DimensionSpec
from ehat_semantics.specs.each_group_by import EachGroupBy
from ehat_semantics.specs.entity_spec import EntitySpec
from ehat_semantics.specs.group_by_metric_spec import GroupByMetricSpec
from ehat_semantics.specs.instance_spec import InstanceSpec
from ehat_semantics.specs.linkable_spec_set import LinkableSpecSet
from ehat_semantics.specs.metric_spec import MetricSpec
from ehat_semantics.specs.order_by_spec import OrderBySpec
from ehat_semantics.specs.time_dimension_spec import TimeDimensionSpec
from ehat_semantics.toolkit.dataclass_helpers import fast_frozen_dataclass
from ehat_semantics.toolkit.ehat_logging.lazy_formattable import LazyFormat

from ehat_semantic_interfaces.dataclass_serialization import SerializableDataclass
from ehat_semantic_interfaces.implementations.filters.where_filter import PydanticWhereFilterIntersection
from ehat_semantic_interfaces.protocols import WhereFilterIntersection


@fast_frozen_dataclass()
class InputSpecOrder:
    """Represents the order of specs in the query input."""

    group_by_item_specs: tuple[InstanceSpec, ...]
    metric_specs: tuple[MetricSpec, ...]

    def __post_init__(self) -> None:  # noqa: D105
        spec_to_count: defaultdict[InstanceSpec, int] = defaultdict(int)

        for spec in self.group_by_item_specs + self.metric_specs:
            spec_to_count[spec] += 1

        duplicate_specs = {spec: count for spec, count in spec_to_count.items() if count > 1}

        if duplicate_specs:
            raise EhatInternalError(
                LazyFormat(
                    "Duplicate specs found in the order",
                    duplicate_specs=duplicate_specs,
                    input_spec_order=self,
                )
            )


@dataclass(frozen=True)
class EhatQuerySpec(SerializableDataclass):
    """Specs needed for running a query."""

    metric_specs: Tuple[MetricSpec, ...] = ()
    dimension_specs: Tuple[DimensionSpec, ...] = ()
    entity_specs: Tuple[EntitySpec, ...] = ()
    time_dimension_specs: Tuple[TimeDimensionSpec, ...] = ()
    group_by_metric_specs: Tuple[GroupByMetricSpec, ...] = ()
    # Describes the items in `dimension_specs` that are from an `EACH(...)`.
    each_group_bys: Tuple[EachGroupBy, ...] = ()
    order_by_specs: Tuple[OrderBySpec, ...] = ()
    time_range_constraint: Optional[TimeRangeConstraint] = None
    limit: Optional[int] = None
    filter_intersection: WhereFilterIntersection = field(
        default_factory=lambda: PydanticWhereFilterIntersection(where_filters=[])
    )
    filter_spec_resolution_lookup: FilterSpecResolutionLookUp = FilterSpecResolutionLookUp.empty_instance()
    min_max_only: bool = False
    apply_group_by: bool = True

    # Use the following to track the order in which specs were provided in the query input.
    input_spec_order: InputSpecOrder = field(
        default_factory=lambda: InputSpecOrder(group_by_item_specs=(), metric_specs=())
    )

    @property
    def linkable_specs(self) -> LinkableSpecSet:  # noqa: D102
        return LinkableSpecSet(
            dimension_specs=self.dimension_specs,
            time_dimension_specs=self.time_dimension_specs,
            entity_specs=self.entity_specs,
            group_by_metric_specs=self.group_by_metric_specs,
        )

    @property
    def overlapping_group_bys(self) -> Tuple[str, ...]:
        """The columns of all `EACH(...)` in the result. A row of the source can be in many of their groups.

        The groups don't add up to the total, so don't show them as parts of it, e.g. in a pie chart.
        """
        each_specs = set(itertools.chain.from_iterable(each.specs for each in self.each_group_bys))
        return tuple(spec.dunder_name for spec in self.dimension_specs if spec in each_specs)

    def with_time_range_constraint(self, time_range_constraint: Optional[TimeRangeConstraint]) -> EhatQuerySpec:
        """Return a query spec that's the same as self but with a different time_range_constraint."""
        return EhatQuerySpec(
            metric_specs=self.metric_specs,
            dimension_specs=self.dimension_specs,
            entity_specs=self.entity_specs,
            time_dimension_specs=self.time_dimension_specs,
            group_by_metric_specs=self.group_by_metric_specs,
            each_group_bys=self.each_group_bys,
            order_by_specs=self.order_by_specs,
            time_range_constraint=time_range_constraint,
            limit=self.limit,
            filter_intersection=self.filter_intersection,
            filter_spec_resolution_lookup=self.filter_spec_resolution_lookup,
            min_max_only=self.min_max_only,
            apply_group_by=self.apply_group_by,
            input_spec_order=self.input_spec_order,
        )
