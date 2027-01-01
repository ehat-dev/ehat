from __future__ import annotations

import logging

import pytest

from ehat.protocols.sql_client import SqlClient, SqlEngine

logger = logging.getLogger(__name__)


@pytest.mark.duckdb_only
def test_duckdb_only(sql_client: SqlClient) -> None:
    """Check that the `duckdb_only` skips tests when the tests are run with another SQL engine.

    This depends on the `pytest_runtest_setup` hook in `setup_fixtures.py`.
    """
    duckdb_engine_type = SqlEngine.DUCKDB
    engine_type_under_test = sql_client.sql_engine_type
    assert engine_type_under_test is duckdb_engine_type, (
        f"This test should have only been run when using {duckdb_engine_type}, but the engine type under test is"
        f" {engine_type_under_test}"
    )


@pytest.mark.clickhouse_only
def test_clickhouse_only(sql_client: SqlClient) -> None:
    """Check that the `clickhouse_only` skips tests when the tests are run with another SQL engine.

    This depends on the `pytest_runtest_setup` hook in `setup_fixtures.py`.
    """
    clickhouse_engine_type = SqlEngine.CLICKHOUSE
    engine_type_under_test = sql_client.sql_engine_type
    assert engine_type_under_test is clickhouse_engine_type, (
        f"This test should have only been run when using {clickhouse_engine_type}, but the engine type under test is"
        f" {engine_type_under_test}"
    )
