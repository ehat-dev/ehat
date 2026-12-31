from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional, Sequence

from ehat_semantics.specs.instance_spec import InstanceSpec
from ehat_semantics.specs.metric_spec import MetricSpec
from ehat_semantics.specs.patterns.spec_pattern import SpecPattern
from ehat_semantics.specs.spec_set import group_specs_by_type
from typing_extensions import override

from ehat_semantic_interfaces.references import MetricReference


@dataclass(frozen=True)
class MetricSpecPattern(SpecPattern):
    """Matches MetricSpecs that have the name in the given metric_reference, with any time dimension."""

    metric_reference: MetricReference
    descending: Optional[bool] = None

    @override
    def match(self, candidate_specs: Iterable[InstanceSpec]) -> Sequence[MetricSpec]:
        spec_set = group_specs_by_type(candidate_specs)
        return tuple(
            metric_spec
            for metric_spec in spec_set.metric_specs
            if metric_spec.element_name == self.metric_reference.element_name
        )
