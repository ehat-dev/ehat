from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from metricflow_semantics.specs.linkable_spec_set import LinkableSpecSet
from metricflow_semantics.specs.spec_set import InstanceSpecSet
from metricflow_semantics.specs.time_dimension_spec import TimeDimensionSpec
from metricflow_semantics.specs.time_window import TimeWindow
from metricflow_semantics.specs.where_filter.where_filter_spec import WhereFilterSpec
from metricflow_semantics.sql.sql_join_type import SqlJoinType
from metricflow_semantics.toolkit.collections.ordered_set import FrozenOrderedSet

from metricflow.dataflow.dataflow_plan import DataflowPlanNode
from metricflow.dataflow.nodes.alias_specs import AliasSpecsNode, SpecToAlias
from metricflow.dataflow.nodes.filter_elements import SelectorNode
from metricflow.dataflow.nodes.join_to_custom_granularity import JoinToCustomGranularityNode
from metricflow.dataflow.nodes.join_to_time_spine import JoinToTimeSpineNode
from metricflow.dataflow.nodes.offset_base_grain_by_custom_grain import OffsetBaseGrainByCustomGrainNode
from metricflow.dataflow.nodes.offset_custom_granularity import OffsetCustomGranularityNode
from metricflow.dataflow.nodes.read_sql_source import ReadSqlSourceNode

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CustomOffsetProjection:
    """Time keys needed at the boundary between a custom offset and the facts."""

    # Shifted dates needed for grouping or for mixed predicates evaluated on the joined rows.
    spine_specs: tuple[TimeDimensionSpec, ...]
    # A whole-period shift preserves every input date even when adjacent periods differ in length.
    shift_period: bool

    @staticmethod
    def for_stage(
        queried_specs: Sequence[TimeDimensionSpec],
        aggregation_specs: Sequence[TimeDimensionSpec],
        predicates: Sequence[WhereFilterSpec],
        offset_grain: str,
        final: bool,
    ) -> CustomOffsetProjection:
        """Intermediate shifts must keep the physical key for the next shift."""
        operands = (
            spec
            for predicate in predicates
            for spec in predicate.linkable_spec_set.time_dimension_specs
            if spec in aggregation_specs
        )
        return CustomOffsetProjection(
            spine_specs=tuple(FrozenOrderedSet((*queried_specs, *operands))),
            shift_period=final and {spec.time_granularity_name for spec in queried_specs} == {offset_grain},
        )


def custom_mappings(
    queried_specs: LinkableSpecSet, predicates: Sequence[WhereFilterSpec], projected: Sequence[TimeDimensionSpec] = ()
) -> tuple[TimeDimensionSpec, ...]:
    """Resolve only calendars consumed at this stage, after replacing the aggregation date."""
    required = queried_specs.merge(LinkableSpecSet.merge_iterable(p.linkable_spec_set for p in predicates)).dedupe()
    return tuple(spec for spec in required.time_dimension_specs_with_custom_grain if spec not in projected)


def time_spine_projection(
    required_specs: Sequence[TimeDimensionSpec], available_custom_grains: Sequence[str]
) -> tuple[tuple[TimeDimensionSpec, ...], tuple[TimeDimensionSpec, ...]]:
    """Return directly projected keys and custom mappings to join on their base dates."""
    to_join = tuple(
        spec
        for spec in required_specs
        if spec.has_custom_grain and spec.time_granularity_name not in available_custom_grains
    )
    # Multiple grains can require the same base key, e.g. (alien_day, day, hour).
    inputs = FrozenOrderedSet(spec.with_base_grain() if spec in to_join else spec for spec in required_specs)
    return tuple(inputs), to_join


def alias_time_spine(source: ReadSqlSourceNode, requested: Sequence[TimeDimensionSpec]) -> AliasSpecsNode:
    """Expose the physical calendar columns under the requested time keys."""
    return AliasSpecsNode.create(
        parent_node=source,
        change_specs=tuple(
            SpecToAlias(
                input_spec=source.data_set.instance_from_time_dimension_grain_and_date_part(
                    time_granularity_name=spec.time_granularity_name, date_part=spec.date_part
                ).spec,
                output_spec=spec,
            )
            for spec in requested
        ),
    )


def build_period_offset(
    source: ReadSqlSourceNode, offset_window: TimeWindow, required_specs: Sequence[TimeDimensionSpec]
) -> DataflowPlanNode:
    """Pair shifted period labels and alternate calendar lookups by their original spine date."""
    secondary = tuple(
        spec
        for spec in required_specs
        if spec.has_custom_grain and spec.time_granularity_name != offset_window.granularity
    )
    period_node = OffsetCustomGranularityNode.create(
        time_spine_node=source,
        offset_window=offset_window,
        required_time_spine_specs=tuple(spec for spec in required_specs if spec not in secondary),
    )
    if not secondary:
        return period_node

    # A fiscal filter needs the shifted physical date, while the displayed period's
    # year and bounds still depend on its label. Both sides have one row per source date.
    source_key = source.data_set.instance_from_time_dimension_grain_and_date_part(
        time_granularity_name=offset_window.granularity
    ).spec.with_base_grain()
    physical_node: DataflowPlanNode
    if offset_window.count:
        physical_node = OffsetBaseGrainByCustomGrainNode.create(
            time_spine_node=source,
            offset_window=offset_window,
            required_time_spine_specs=TimeDimensionSpec.with_base_grains(secondary),
        )
    else:
        # Gap filling already uses output dates. Skip the ordinal lookup and both LEAD(..., 0) windows.
        physical_node = alias_time_spine(source, TimeDimensionSpec.with_base_grains((source_key, *secondary)))
    for spec in secondary:
        physical_node = JoinToCustomGranularityNode.create(parent_node=physical_node, time_dimension_spec=spec)

    # Drop the ordinal dates before combining branches. They may share names with label-derived keys.
    return JoinToTimeSpineNode.create(
        metric_source_node=SelectorNode.create(
            parent_node=physical_node,
            include_specs=InstanceSpecSet(time_dimension_specs=(source_key,) + secondary),
        ),
        time_spine_node=period_node,
        requested_agg_time_dimension_specs=period_node.required_time_spine_specs,
        join_on_time_dimension_specs=(source_key,),
        join_type=SqlJoinType.INNER,
    )
