"""Track where MetricFlow v2 and ehat return different results for the same definitions, rows and query.

`metricflow_v2_sql.json` is MetricFlow v2's SQL for each case in `expected_results.yaml`. To update it, run
`examples/sf_civic/metricflow_v2/compile_cases.py`. `metricflow_v2_differences.yaml` explains each case that differs.
"""
from __future__ import annotations

import enum
import json
import logging
from typing import Any, Dict, Optional, Tuple

import pytest
import yaml
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration

from ehat.data_table.ehat_table import EhatDataTable
from ehat.engine.ehat_engine import EhatEngine
from ehat_semantic_interfaces.implementations.base import FrozenBaseModel
from tests_ehat.fixtures.sql_clients.ddl_sql_client import SqlClientWithDDLMethods
from tests_ehat.sf_civic.conftest import SF_CIVIC_DIRECTORY
from tests_ehat.sf_civic.test_sf_civic_results import ExpectedResult, load_expected_results
from tests_ehat.sql.compare_data_table import check_data_tables_are_equal

logger = logging.getLogger(__name__)

# The schema name that `compile_cases.py` puts in the SQL.
_SCHEMA_IN_SQL = '"sf_civic_source"'


class DifferenceCause(enum.Enum):
    """Why MetricFlow v2 doesn't return the expected rows."""

    # MetricFlow v2 returns a wrong answer.
    V2_BUG = "v2_bug"
    # MetricFlow v2 defines the result differently, and both definitions make sense.
    DESIGN = "design"
    # MetricFlow v2's converter can't carry over this definition, or drops part of it.
    CONVERTER = "converter"
    # The definition is converted, but MetricFlow v2 refuses to compile the query.
    V2_REFUSES = "v2_refuses"


class V2Difference(FrozenBaseModel):
    """One case in `metricflow_v2_differences.yaml`."""

    # Pydantic feature to throw errors on extra fields.
    class Config:  # noqa: D106
        extra = "forbid"

    name: str
    cause: DifferenceCause
    about: str
    # What MetricFlow v2 returns, or nothing if there is no SQL to run.
    rows: Optional[Tuple[Tuple[Any, ...], ...]] = None  # type: ignore[misc]


def _load_differences() -> Dict[str, V2Difference]:
    with open(SF_CIVIC_DIRECTORY / "metricflow_v2_differences.yaml") as fp:
        return {item["name"]: V2Difference(**item) for item in yaml.safe_load(fp)}


def _load_v2_sql() -> Dict[str, Optional[str]]:
    with open(SF_CIVIC_DIRECTORY / "metricflow_v2_sql.json") as fp:
        return {name: result.get("sql") for name, result in json.load(fp).items()}


_DIFFERENCES = _load_differences()
_V2_SQL = _load_v2_sql()


def test_every_case_is_compared() -> None:
    """A new case needs new SQL from `compile_cases.py`, and a removed case leaves nothing behind."""
    case_names = {case.name for case in load_expected_results()}
    assert set(_V2_SQL) == case_names
    assert set(_DIFFERENCES) <= case_names


@pytest.mark.parametrize("case", load_expected_results(), ids=lambda case: case.name)
@pytest.mark.duckdb_only
def test_v2_result(
    ehat_test_configuration: EhatTestConfiguration,
    sf_civic_engine: EhatEngine,
    ddl_sql_client: SqlClientWithDDLMethods,
    case: ExpectedResult,
) -> None:
    """MetricFlow v2 returns ehat's expected rows, except for the listed differences.

    This fails when a difference appears, changes or goes away. `sf_civic_engine` is here because it loads the tables.
    """
    difference = _DIFFERENCES.get(case.name)
    sql = _V2_SQL[case.name]
    if sql is None:
        assert difference is not None and difference.rows is None, "List this case as one that v2 can't run."
        return

    assert difference is None or difference.rows is not None, "MetricFlow v2 can now run this case."
    expected_rows = case.rows if difference is None else difference.rows
    assert expected_rows is not None
    actual = ddl_sql_client.query(sql.replace(_SCHEMA_IN_SQL, f'"{ehat_test_configuration.ehat_system_schema}"'))
    check_data_tables_are_equal(
        expected_table=EhatDataTable.create_from_rows(column_names=case.columns, rows=expected_rows),
        actual_table=actual,
        ignore_order=not case.rows_are_ordered,
    )
    if difference is not None:
        assert sorted(map(str, expected_rows)) != sorted(map(str, case.rows)), "This case no longer differs."
