"""Track where MetricFlow v2 and ehat return different results for the same definitions, rows and query.

`metricflow_v2_sql.json` is MetricFlow v2's SQL for each case in `cases/`. To update it, run
`examples/sf_civic/metricflow_v2/compile_cases.py`. `metricflow_v2` in a case explains why it differs.
"""
from __future__ import annotations

import json
import logging
from typing import Dict, Optional

import pytest
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration

from ehat.data_table.ehat_table import EhatDataTable
from ehat.engine.ehat_engine import EhatEngine
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from tests_ehat.fixtures.sql_clients.ddl_sql_client import SqlClientWithDDLMethods
from tests_ehat.sf_civic.expected_results import SF_CIVIC_DIRECTORY, ExpectedResult, load_expected_results
from tests_ehat.sql.compare_data_table import check_data_tables_are_equal

logger = logging.getLogger(__name__)

# The schema name that `compile_cases.py` puts in the SQL.
_SCHEMA_IN_SQL = '"sf_civic_source"'


def _load_v2_sql() -> Dict[str, Optional[str]]:
    with open(SF_CIVIC_DIRECTORY / "metricflow_v2_sql.json") as fp:
        return {name: result.get("sql") for name, result in json.load(fp).items()}


_V2_SQL = _load_v2_sql()


def test_every_case_is_compared() -> None:
    """A new case needs new SQL from `compile_cases.py`, and a removed case leaves nothing behind."""
    assert set(_V2_SQL) == {case.name for case in load_expected_results()}


@pytest.mark.parametrize("case", load_expected_results(), ids=lambda case: case.name)
@pytest.mark.duckdb_only
def test_v2_result(
    ehat_test_configuration: EhatTestConfiguration,
    sf_civic_manifest: PydanticSemanticManifest,
    sf_civic_engine: EhatEngine,
    ddl_sql_client: SqlClientWithDDLMethods,
    case: ExpectedResult,
) -> None:
    """MetricFlow v2 returns ehat's expected rows, unless the case says otherwise.

    This fails when a difference appears, changes or goes away. `sf_civic_engine` is here because it loads the tables.
    """
    difference = case.metricflow_v2
    sql = _V2_SQL[case.name]
    if sql is None:
        assert difference is not None and difference.rows is None, "Add `metricflow_v2` without rows to this case."
        return

    assert difference is None or difference.rows is not None, "MetricFlow v2 can now run this case."
    expected_rows = case.rows if difference is None else difference.rows
    assert expected_rows is not None
    is_ordered = case.has_order(sf_civic_manifest)
    actual = ddl_sql_client.query(sql.replace(_SCHEMA_IN_SQL, f'"{ehat_test_configuration.ehat_system_schema}"'))
    check_data_tables_are_equal(
        expected_table=EhatDataTable.create_from_rows(column_names=case.columns, rows=expected_rows),
        actual_table=actual,
        ignore_order=not is_ordered,
    )
    if difference is not None:
        v2_rows, ehat_rows = (tuple(map(str, rows)) for rows in (expected_rows, case.rows))
        if not is_ordered:
            v2_rows, ehat_rows = tuple(sorted(v2_rows)), tuple(sorted(ehat_rows))
        assert v2_rows != ehat_rows, "This case no longer differs."
