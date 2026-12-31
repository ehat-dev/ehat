from __future__ import annotations

import logging
from typing import Mapping

from metricflow_semantics.instances import InstanceSet
from metricflow_semantics.specs.column_assoc import ColumnAssociation, ColumnAssociationResolver
from metricflow_semantics.specs.instance_spec import InstanceSpec

logger = logging.getLogger(__name__)


class IntermediateMetricColumnResolver(ColumnAssociationResolver):
    """Keep physical metric names through combines and ordering until the final alias projection."""

    def __init__(self, resolver: ColumnAssociationResolver, instance_set: InstanceSet) -> None:  # noqa: D107
        self._resolver = resolver
        self._instance_set = instance_set
        self._metric_columns: dict[InstanceSpec, ColumnAssociation] = {
            metric.spec.without_filter_specs(): metric.associated_column
            for metric in instance_set.metric_instances
            if metric.associated_column != resolver.resolve_spec(metric.spec)
        }

    def metric_name_swaps(self) -> Mapping[str, str]:
        """Exchange each conflicting metric name with the distinct name used for its numeric column."""
        swaps = {}
        for spec, association in self._metric_columns.items():
            name = self._resolver.resolve_spec(spec).column_name
            swaps[name] = association.column_name
            swaps[association.column_name] = name
        return swaps

    def resolve_spec(self, spec: InstanceSpec) -> ColumnAssociation:  # noqa: D102
        if self._metric_columns:
            override_column = self._metric_columns.get(spec.without_filter_specs())
            if override_column is not None:
                return override_column
        return self._resolver.resolve_spec(spec)

    def with_options(self, dunder_prefix_simple_metric_inputs: bool) -> IntermediateMetricColumnResolver:  # noqa: D102
        return IntermediateMetricColumnResolver(
            self._resolver.with_options(dunder_prefix_simple_metric_inputs), self._instance_set
        )

    def filter_aliases(self, output_instance_set: InstanceSet) -> tuple[Mapping[str, str], Mapping[str, str]]:
        """Map physical columns to filter names and restore output names after applying the predicate."""
        output_alias_by_spec = {
            instance.spec: instance.associated_column.column_name for instance in output_instance_set.as_tuple
        }
        reserved_aliases = set(output_alias_by_spec.values())

        # Legacy filters can refer to simple metric inputs without the dunder. Keep the prefix when
        # another column owns the bare name, e.g. Entity('geo') must read geo while SUM reads __geo.
        filter_resolver = self.with_options(dunder_prefix_simple_metric_inputs=False)
        input_to_filter_alias = {}
        filter_to_output_alias = {}
        for instance in self._instance_set.as_tuple:
            output_alias = output_alias_by_spec[instance.spec]
            filter_alias = filter_resolver.resolve_spec(instance.spec).column_name
            if filter_alias in reserved_aliases:
                filter_alias = output_alias
            input_to_filter_alias[instance.associated_column.column_name] = filter_alias
            filter_to_output_alias[filter_alias] = output_alias
        return input_to_filter_alias, filter_to_output_alias
