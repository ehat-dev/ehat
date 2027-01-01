from __future__ import annotations

import logging
from typing import Iterable, Tuple

from ehat_semantics.naming.linkable_spec_name import StructuredLinkableSpecName
from ehat_semantics.specs.instance_spec import LinkableInstanceSpec
from ehat_semantics.specs.spec_set import group_specs_by_type

logger = logging.getLogger(__name__)


def candidate_path_names(specs: Iterable[LinkableInstanceSpec]) -> Tuple[str, ...]:
    """Return the sorted, distinct names that can be used in a query to get the specs.

    A name can't have a date part, so for those specs, this is the name to use with `date_part_name`. For a metric in a
    filter, it's the name to use in `group_by`.
    """
    spec_set = group_specs_by_type(specs)
    names = {
        StructuredLinkableSpecName(
            entity_link_names=tuple(entity_link.element_name for entity_link in spec.entity_links),
            element_name=spec.element_name,
            time_granularity_name=spec.time_granularity_name if spec.date_part is None else None,
        ).dunder_name
        for spec in spec_set.time_dimension_specs
    }
    names.update(spec.dunder_name for spec in spec_set.dimension_specs + spec_set.entity_specs)
    names.update(spec.metric_subquery_entity_spec.dunder_name for spec in spec_set.group_by_metric_specs)
    return tuple(sorted(names))
