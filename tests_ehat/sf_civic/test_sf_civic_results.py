from __future__ import annotations

import datetime
import logging
from typing import Any, Optional, Tuple

import pytest
import yaml

from ehat.data_table.ehat_table import EhatDataTable
from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from ehat_semantic_interfaces.implementations.base import FrozenBaseModel
from tests_ehat.sf_civic.conftest import SF_CIVIC_DIRECTORY
from tests_ehat.sql.compare_data_table import check_data_tables_are_equal

logger = logging.getLogger(__name__)


class ExpectedResult(FrozenBaseModel):
    """One case in `expected_results.yaml`."""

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
    # Ask for only the smallest and largest value of the group-by item.
    min_max_only: bool = False
    rows_are_ordered: bool = False
    columns: Tuple[str, ...]
    # `Any` keeps the values as YAML reads them. With a union, pydantic can change them, e.g. 15.5 to 15.
    rows: Tuple[Tuple[Any, ...], ...]  # type: ignore[misc]


def _start_of_day(day: Optional[datetime.date]) -> Optional[datetime.datetime]:
    return None if day is None else datetime.datetime.combine(day, datetime.time.min)


def load_expected_results() -> Tuple[ExpectedResult, ...]:
    """Read `expected_results.yaml`."""
    with open(SF_CIVIC_DIRECTORY / "expected_results.yaml") as fp:
        return tuple(ExpectedResult(**case) for case in yaml.safe_load(fp))


@pytest.mark.parametrize("sql_optimization_level", (SqlOptimizationLevel.O0, SqlOptimizationLevel.default_level()))
@pytest.mark.parametrize("case", load_expected_results(), ids=lambda case: case.name)
def test_result(
    sf_civic_engine: EhatEngine, case: ExpectedResult, sql_optimization_level: SqlOptimizationLevel
) -> None:
    """Ehat returns the right rows, whether or not the SQL is optimized."""
    start, end = case.time_range or (None, None)
    actual = sf_civic_engine.query(
        EhatQueryRequest.create(
            saved_query_name=case.saved_query,
            metric_names=case.metrics,
            group_by_names=case.group_by,
            where_constraints=case.where,
            time_constraint_start=_start_of_day(start),
            time_constraint_end=_start_of_day(end),
            min_max_only=case.min_max_only,
            sql_optimization_level=sql_optimization_level,
        )
    ).result_df
    assert actual is not None
    assert tuple(actual.column_names) == case.columns
    check_data_tables_are_equal(
        expected_table=EhatDataTable.create_from_rows(column_names=case.columns, rows=case.rows),
        actual_table=actual,
        ignore_order=not case.rows_are_ordered,
    )
