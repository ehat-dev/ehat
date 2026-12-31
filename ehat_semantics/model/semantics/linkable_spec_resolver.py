from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Iterable, Optional

from ehat_semantics.model.semantics.element_filter import GroupByItemSetFilter
from ehat_semantics.model.semantics.linkable_element_set_base import BaseGroupByItemSet

from ehat_semantic_interfaces.references import (
    MetricReference,
)
from ehat_semantic_interfaces.type_enums import TimeGranularity

logger = logging.getLogger(__name__)


class GroupByItemSetResolver(ABC):
    """Resolves available group-by items for simple-metric inputs and metrics."""

    @abstractmethod
    def get_set_for_distinct_values_query(
        self,
        set_filter: Optional[GroupByItemSetFilter] = None,
    ) -> BaseGroupByItemSet:
        """Returns queryable items for a distinct group-by-item values query.

        A distinct group-by-item values query does not include any metrics.
        """
        raise NotImplementedError

    @abstractmethod
    def get_common_set(
        self,
        metric_references: Iterable[MetricReference] = (),
        set_filter: Optional[GroupByItemSetFilter] = None,
        joins_disallowed: bool = False,
        metric_time_grain: Optional[TimeGranularity] = None,
    ) -> BaseGroupByItemSet:
        """Gets the set of the valid group-by items common to all inputs.

        If `metric_time_grain` is set, `metric_time` has that grain instead of the one of each metric's own aggregation
        time dimension.
        """
        raise NotImplementedError
