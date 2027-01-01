from __future__ import annotations

import json
import logging
import os
import warnings
from typing import Generator

import pytest
from _pytest.fixtures import FixtureRequest
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.toolkit.ehat_logging.lazy_formattable import LazyFormat
from sqlalchemy import create_engine, make_url

from ehat.protocols.sql_client import SqlClient, SqlEngine
from ehat.sql.render.big_query import BigQuerySqlPlanRenderer
from ehat.sql.render.clickhouse import ClickHouseSqlPlanRenderer
from ehat.sql.render.databricks import DatabricksSqlPlanRenderer
from ehat.sql.render.duckdb_renderer import DuckDbSqlPlanRenderer
from ehat.sql.render.postgres import PostgresSQLSqlPlanRenderer
from ehat.sql.render.redshift import RedshiftSqlPlanRenderer
from ehat.sql.render.snowflake import SnowflakeSqlPlanRenderer
from tests_ehat.fixtures.connection_url import SqlEngineConnectionParameterSet
from tests_ehat.fixtures.sql_clients.common_client import SqlDialect
from tests_ehat.fixtures.sql_clients.ddl_sql_client import SqlClientWithDDLMethods
from tests_ehat.fixtures.sql_clients.sqlalchemy_ddl_client import SqlAlchemyDDLSqlClient
from tests_ehat.fixtures.sql_clients.sqlalchemy_url_builder import SqlAlchemyUrlBuilder

logger = logging.getLogger(__name__)


def make_test_sql_client(url: str, password: str, schema: str) -> SqlClientWithDDLMethods:
    """Build the SQL client used by engine-backed ehat tests.

    Most engines can be exercised through a single SqlAlchemy engine and the matching ehat renderer. BigQuery
    needs a separate dry-run engine because BigQuery dry runs are enabled through URL query parameters rather than
    per-query flags. Keeping that branch here makes the fixture boundary explicit and keeps engine-specific behavior
    out of individual tests.
    """
    connection_params = SqlEngineConnectionParameterSet.create_from_url(url)
    dialect = SqlDialect(connection_params.dialect)

    if dialect is SqlDialect.SPARK:
        # Only the Spark environment has PySpark.
        from tests_ehat.fixtures.sql_clients.spark_ddl_client import SparkDDLSqlClient

        return SparkDDLSqlClient()

    # Build SqlAlchemy URL
    sqlalchemy_url = SqlAlchemyUrlBuilder.build_url(connection_params, password, schema)

    if dialect is SqlDialect.BIGQUERY:
        # `strict=False` required to work with BQ password characters.
        bq_credentials = json.loads(password, strict=False)
        engine = create_engine(
            sqlalchemy_url,
            pool_pre_ping=True,  # Verify connections before using
            echo=False,  # Set to True for SQL logging
            credentials_info=bq_credentials,
        )
        # copy and update the base URL to add the dry_run query parameter
        dry_run_url = make_url(sqlalchemy_url).update_query_dict({"dry_run": "true"})
        dry_run_engine = create_engine(
            dry_run_url,
            pool_pre_ping=True,  # Verify connections before using
            echo=False,  # Set to True for SQL logging
            credentials_info=bq_credentials,
        )
    elif dialect is SqlDialect.SNOWFLAKE:
        # Service users can't have a password. They log in with a private key: unencrypted PKCS #8 DER in Base64, which
        # is a `.p8` file without its first and last line.
        engine = create_engine(sqlalchemy_url, pool_pre_ping=True, connect_args={"private_key": password})
        dry_run_engine = engine
    else:
        # Create engine with connection pooling
        engine = create_engine(
            sqlalchemy_url,
            pool_pre_ping=True,  # Verify connections before using
            echo=False,  # Set to True for SQL logging
        )
        dry_run_engine = engine

    # Map dialect to engine type and renderer
    dialect_mapping = {
        SqlDialect.DUCKDB: (SqlEngine.DUCKDB, DuckDbSqlPlanRenderer()),
        SqlDialect.DATABRICKS: (SqlEngine.DATABRICKS, DatabricksSqlPlanRenderer()),
        SqlDialect.POSTGRESQL: (SqlEngine.POSTGRES, PostgresSQLSqlPlanRenderer()),
        SqlDialect.SNOWFLAKE: (SqlEngine.SNOWFLAKE, SnowflakeSqlPlanRenderer()),
        SqlDialect.REDSHIFT: (SqlEngine.REDSHIFT, RedshiftSqlPlanRenderer()),
        SqlDialect.BIGQUERY: (SqlEngine.BIGQUERY, BigQuerySqlPlanRenderer()),
        SqlDialect.CLICKHOUSE: (SqlEngine.CLICKHOUSE, ClickHouseSqlPlanRenderer()),
    }

    if dialect not in dialect_mapping:
        raise ValueError(f"Unsupported dialect: {dialect}")

    sql_engine_type, sql_plan_renderer = dialect_mapping[dialect]

    return SqlAlchemyDDLSqlClient(
        engine=engine,
        sql_engine_type=sql_engine_type,
        sql_plan_renderer=sql_plan_renderer,
        dry_run_engine=dry_run_engine,
    )


@pytest.fixture(scope="session")
def ddl_sql_client(
    ehat_test_configuration: EhatTestConfiguration,
) -> Generator[SqlClientWithDDLMethods, None, None]:
    """Provide a DDL-capable SQL client for the configured test engine.

    Tests use this fixture for schema setup, data loading, and teardown because those operations require capabilities
    beyond the regular `SqlClient` protocol. Persistent source-schema runs intentionally keep the source schema after
    the session so expensive fixture data can be reused by later engine-specific snapshot runs.
    """
    sql_client = make_test_sql_client(
        url=ehat_test_configuration.sql_engine_url,
        password=ehat_test_configuration.sql_engine_password,
        schema=ehat_test_configuration.ehat_source_schema,
    )
    logger.debug(LazyFormat(lambda: f"Creating schema '{ehat_test_configuration.ehat_system_schema}'"))
    sql_client.create_schema(ehat_test_configuration.ehat_system_schema)
    if ehat_test_configuration.ehat_system_schema != ehat_test_configuration.ehat_source_schema:
        logger.debug(LazyFormat(lambda: f"Creating schema '{ehat_test_configuration.ehat_source_schema}'"))
        sql_client.create_schema(ehat_test_configuration.ehat_source_schema)

    yield sql_client

    logger.debug(LazyFormat(lambda: f"Dropping schema '{ehat_test_configuration.ehat_system_schema}'"))
    sql_client.drop_schema(ehat_test_configuration.ehat_system_schema, cascade=True)
    if (
        ehat_test_configuration.ehat_system_schema != ehat_test_configuration.ehat_source_schema
        and not ehat_test_configuration.use_persistent_source_schema
    ):
        logger.debug(LazyFormat(lambda: f"Dropping schema '{ehat_test_configuration.ehat_source_schema}'"))
        sql_client.drop_schema(ehat_test_configuration.ehat_source_schema, cascade=True)

    sql_client.close()
    return None


@pytest.fixture(scope="session")
def sql_client(ddl_sql_client: SqlClientWithDDLMethods) -> SqlClient:
    """Expose the DDL-capable fixture as the standard SqlClient used by query tests."""
    return ddl_sql_client


@pytest.fixture(scope="session", autouse=True)
def warn_user_about_slow_tests_without_parallelism(  # noqa: D103
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
) -> None:
    worker_count_env_var = os.environ.get("PYTEST_XDIST_WORKER_COUNT", "1")
    try:
        num_workers = int(worker_count_env_var)
    except ValueError as e:
        raise ValueError(
            f"Could not convert environment variable PYTEST_XDIST_WORKER_COUNT to int! "
            f"Value in environ was: {worker_count_env_var}"
        ) from e

    num_items = len(request.session.items)
    dialect = SqlDialect(
        SqlEngineConnectionParameterSet.create_from_url(ehat_test_configuration.sql_engine_url).dialect
    )

    if num_workers > 1 or num_items < 10:
        return

    if (dialect is SqlDialect.DUCKDB or dialect is SqlDialect.POSTGRESQL) and num_items < 30:
        return

    if num_items > 10:
        warnings.warn(
            f"This test session with {dialect.name} and {num_items} item(s) is running with {num_workers} worker(s). "
            f'Consider using the pytest-xdist option "-n <number of workers>" to parallelize execution and speed '
            f"up the session."
        )
