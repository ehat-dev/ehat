from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Iterable, Sequence, Tuple

from ehat_semantics.specs.instance_spec import InstanceSpec, LinkableInstanceSpec
from ehat_semantics.specs.patterns.spec_pattern import SpecPattern
from ehat_semantics.specs.spec_set import group_specs_by_type
from typing_extensions import override

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FullNamePattern(SpecPattern):
    """Matches the items with exactly these entities and this element, at any time grain.

    e.g. `(customer, country)` matches `customer__country`, but not `order__customer__country`.
    """

    full_name: Tuple[str, ...]

    @override
    def match(self, candidate_specs: Iterable[InstanceSpec]) -> Sequence[LinkableInstanceSpec]:
        return tuple(
            spec
            for spec in group_specs_by_type(candidate_specs).linkable_specs
            if spec.element_name == self.full_name[-1]
            and tuple(entity_link.element_name for entity_link in spec.entity_links) == self.full_name[:-1]
        )
