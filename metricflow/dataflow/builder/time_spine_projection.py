from __future__ import annotations

import logging
from collections.abc import Sequence

from metricflow_semantics.specs.time_dimension_spec import TimeDimensionSpec
from metricflow_semantics.toolkit.collections.ordered_set import FrozenOrderedSet

from metricflow.dataflow.nodes.alias_specs import AliasSpecsNode, SpecToAlias
from metricflow.dataflow.nodes.read_sql_source import ReadSqlSourceNode

logger = logging.getLogger(__name__)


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
