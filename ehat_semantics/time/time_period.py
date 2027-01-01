from __future__ import annotations

import datetime
import logging
from abc import ABC, abstractmethod
from typing import Optional

from ehat_semantics.filters.time_constraint import TimeRangeConstraint

from ehat_semantic_interfaces.type_enums import TimeGranularity

logger = logging.getLogger(__name__)


class TimePeriodAdjuster(ABC):
    """Interface to simplify switching time-period adjustment-logic from `pandas` to `dateutil`."""

    @abstractmethod
    def adjust_to_start_of_period(
        self, time_granularity: TimeGranularity, date_to_adjust: datetime.datetime
    ) -> datetime.datetime:
        """Adjust to start of period if not at end already."""
        raise NotImplementedError

    @abstractmethod
    def adjust_to_end_of_period(
        self, time_granularity: TimeGranularity, date_to_adjust: datetime.datetime
    ) -> datetime.datetime:
        """Adjust to end of period if not at end already."""
        raise NotImplementedError

    @abstractmethod
    def expand_time_constraint_to_fill_granularity(
        self, time_constraint: TimeRangeConstraint, granularity: TimeGranularity
    ) -> TimeRangeConstraint:
        """Change the time range so that the ends are at the ends of the appropriate time granularity windows.

        e.g. [2020-01-15, 2020-2-15] with MONTH granularity -> [2020-01-01, 2020-02-29]
        """
        raise NotImplementedError

    @abstractmethod
    def expand_time_constraint_for_cumulative_metric(
        self, time_constraint: TimeRangeConstraint, granularity: Optional[TimeGranularity], count: int
    ) -> Optional[TimeRangeConstraint]:
        """Return the input range for a cumulative window, or None when all prior facts are needed.

        e.g. if the metric is weekly-active-users (window = 1 week) it moves time_constraint.start one week earlier
        """
        raise NotImplementedError

    @abstractmethod
    def shift_time_constraint_back(
        self, time_constraint: TimeRangeConstraint, granularity: TimeGranularity, count: int
    ) -> Optional[TimeRangeConstraint]:
        """Move both ends of the time range to an earlier time, or return None if `datetime` can't represent it.

        e.g. [2020-03-01, 2020-03-31] and 1 MONTH -> [2020-02-01, 2020-02-29]
        """
        raise NotImplementedError
