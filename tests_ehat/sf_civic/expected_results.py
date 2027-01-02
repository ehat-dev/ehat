"""Read the queries in `cases/` and the rows that they must return."""
from __future__ import annotations

import datetime
import enum
import logging
from pathlib import Path
from typing import Any, Optional, Sequence, Tuple

import yaml

from ehat.engine.ehat_engine import EhatQueryRequest
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from ehat_semantic_interfaces.implementations.base import FrozenBaseModel
from ehat_semantic_interfaces.implementations.saved_query import PydanticSavedQueryQueryParams
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest

logger = logging.getLogger(__name__)

SF_CIVIC_DIRECTORY = Path(__file__).parent


class DifferenceCause(enum.Enum):
    """Why MetricFlow v2 doesn't return the expected rows."""

    # MetricFlow v2 returns a wrong answer.
    V2_BUG = "v2_bug"
    # MetricFlow v2 defines the result differently, and both definitions make sense.
    DESIGN = "design"
    # MetricFlow v2's converter can't carry over this definition or query, or drops part of it.
    CONVERTER = "converter"
    # The definition is converted, but MetricFlow v2 refuses to compile the query.
    V2_REFUSES = "v2_refuses"


class V2Difference(FrozenBaseModel):
    """What MetricFlow v2 does instead of returning the rows of a case."""

    # Pydantic feature to throw errors on extra fields.
    class Config:  # noqa: D106
        extra = "forbid"

    cause: DifferenceCause
    about: str
    # What MetricFlow v2 returns, or nothing if there is no SQL to run.
    rows: Optional[Tuple[Tuple[Any, ...], ...]] = None  # type: ignore[misc]


class ExpectedResult(FrozenBaseModel):
    """One case in `cases/`.

    The rows come from separate, hand-written SQL, never from ehat's own output. Columns are in ehat's output order.
    """

    # Pydantic feature to throw errors on extra fields.
    class Config:  # noqa: D106
        extra = "forbid"

    name: str
    # What the case shows, if the name doesn't say it.
    about: Optional[str] = None
    # Either a saved query or metrics and group-by items.
    saved_query: Optional[str] = None
    metrics: Optional[Tuple[str, ...]] = None
    group_by: Optional[Tuple[str, ...]] = None
    where: Optional[Tuple[str, ...]] = None
    # The first and last day to include.
    time_range: Optional[Tuple[datetime.date, datetime.date]] = None
    # Names to order by, e.g. `-bookings` for the highest number first.
    order_by: Optional[Tuple[str, ...]] = None
    limit: Optional[int] = None
    # Ask for only the smallest and largest value of the group-by item.
    min_max_only: bool = False
    columns: Tuple[str, ...]
    # `Any` keeps the values as YAML reads them. With a union, pydantic can change them, e.g. 15.5 to 15.
    rows: Tuple[Tuple[Any, ...], ...]  # type: ignore[misc]
    # Set if MetricFlow v2 doesn't return the same rows.
    metricflow_v2: Optional[V2Difference] = None

    @property
    def start_time(self) -> Optional[datetime.datetime]:  # noqa: D102
        return _start_of_day(self.time_range[0]) if self.time_range else None

    @property
    def end_time(self) -> Optional[datetime.datetime]:  # noqa: D102
        return _start_of_day(self.time_range[1]) if self.time_range else None

    def create_request(self, is_optimized: bool = True) -> EhatQueryRequest:  # noqa: D102
        return EhatQueryRequest.create(
            saved_query_name=self.saved_query,
            metric_names=self.metrics,
            group_by_names=self.group_by,
            where_constraints=self.where,
            time_constraint_start=self.start_time,
            time_constraint_end=self.end_time,
            order_by_names=self.order_by,
            limit=self.limit,
            min_max_only=self.min_max_only,
            sql_optimization_level=SqlOptimizationLevel.default_level() if is_optimized else SqlOptimizationLevel.O0,
            # `None` means the default ones.
            dataflow_plan_optimizations=None if is_optimized else frozenset(),
        )

    def has_order(self, manifest: PydanticSemanticManifest) -> bool:
        """Whether the query or its saved query says how to order the rows, so that another order is wrong."""
        return bool(self.order_by) or any(params.order_by for params in self._saved_query_params(manifest))

    def has_limit(self, manifest: PydanticSemanticManifest) -> bool:
        """Whether the query or its saved query has a limit."""
        return self.limit is not None or any(params.limit is not None for params in self._saved_query_params(manifest))

    def _saved_query_params(self, manifest: PydanticSemanticManifest) -> Sequence[PydanticSavedQueryQueryParams]:
        return tuple(item.query_params for item in manifest.saved_queries if item.name == self.saved_query)


def _start_of_day(day: datetime.date) -> datetime.datetime:
    return datetime.datetime.combine(day, datetime.time.min)


def load_expected_results() -> Tuple[ExpectedResult, ...]:
    """Read all files in `cases/`. Each has the cases for one topic."""
    cases = tuple(
        ExpectedResult(**case)
        for path in sorted((SF_CIVIC_DIRECTORY / "cases").glob("*.yaml"))
        for case in yaml.safe_load(path.read_text())
    )
    names = [case.name for case in cases]
    duplicate_names = sorted({name for name in names if names.count(name) > 1})
    if duplicate_names:
        raise ValueError(f"Each case needs its own name: {duplicate_names=}")
    return cases
