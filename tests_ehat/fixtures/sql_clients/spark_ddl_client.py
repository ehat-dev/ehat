from __future__ import annotations

import logging
import tempfile

from ehat_semantics.errors.error_classes import SqlBindParametersNotSupportedError
from ehat_semantics.sql.sql_bind_parameters import SqlBindParameterSet
from ehat_semantics.toolkit.ehat_logging.lazy_formattable import LazyFormat
from pyspark.sql import DataFrame, SparkSession
from sqlalchemy import create_engine
from typing_extensions import override

from ehat.data_table.ehat_table import EhatDataTable
from ehat.protocols.sql_client import SqlEngine
from ehat.sql.render.databricks import DatabricksSqlPlanRenderer
from tests_ehat.fixtures.sql_clients.sqlalchemy_ddl_client import SqlAlchemyDDLSqlClient

logger = logging.getLogger(__name__)


class SparkDDLSqlClient(SqlAlchemyDDLSqlClient):
    """Runs the SQL for Databricks on open-source Spark, in this process.

    Databricks SQL is built on Spark SQL, so this finds most SQL that Databricks would reject. It does not cover what
    only Databricks has, such as Unity Catalog and Photon.
    """

    def __init__(self) -> None:  # noqa: D107
        # Spark has no SQLAlchemy dialect. Every method that would use this engine is overridden.
        unused_engine = create_engine("duckdb://")
        super().__init__(
            engine=unused_engine,
            sql_engine_type=SqlEngine.DATABRICKS,
            sql_plan_renderer=DatabricksSqlPlanRenderer(),
            dry_run_engine=unused_engine,
        )
        self._warehouse_directory = tempfile.TemporaryDirectory(prefix="ehat_spark_")
        self._session: SparkSession = (
            SparkSession.builder.master("local[1]")
            .config("spark.ui.enabled", "false")
            .config("spark.sql.warehouse.dir", self._warehouse_directory.name)
            .config("spark.sql.session.timeZone", "UTC")
            # The test tables are tiny, so the default of 200 partitions only makes queries slow.
            .config("spark.sql.shuffle.partitions", 1)
            # Create Parquet tables, since Hive tables need a separate library.
            .config("spark.sql.legacy.createHiveTableByDefault", "false")
            # Like Databricks, accept a string for a timestamp column in an INSERT. This doesn't change SELECTs.
            .config("spark.sql.storeAssignmentPolicy", "LEGACY")
            .getOrCreate()
        )
        self._session.sparkContext.setLogLevel("OFF")

    def _run(self, stmt: str, sql_bind_parameter_set: SqlBindParameterSet) -> DataFrame:
        if sql_bind_parameter_set.param_dict:
            raise SqlBindParametersNotSupportedError(
                f"Bind parameters not yet supported in the Spark client. Params: {sql_bind_parameter_set.param_dict}"
            )
        logger.info(LazyFormat("Running statement on Spark", statement=stmt))
        return self._session.sql(stmt)

    @override
    def query(self, stmt: str, sql_bind_parameter_set: SqlBindParameterSet = SqlBindParameterSet()) -> EhatDataTable:
        data_frame = self._run(stmt, sql_bind_parameter_set)
        return EhatDataTable.create_from_rows(
            column_names=data_frame.columns, rows=[list(row) for row in data_frame.collect()]
        )

    @override
    def execute(self, stmt: str, sql_bind_parameter_set: SqlBindParameterSet = SqlBindParameterSet()) -> None:
        self._run(stmt, sql_bind_parameter_set)

    @override
    def dry_run(self, stmt: str, sql_bind_parameter_set: SqlBindParameterSet = SqlBindParameterSet()) -> None:
        """Check names and types. `EXPLAIN` puts an error in the plan that it returns instead of raising it."""
        plan = "\n".join(str(row) for row in self._run(f"EXPLAIN {stmt}", sql_bind_parameter_set).collect())
        if "Error occurred during query planning" in plan or "AnalysisException" in plan:
            raise RuntimeError(f"Spark dry run failed: {plan}")

    @override
    def close(self) -> None:
        self._session.stop()
        self._warehouse_directory.cleanup()
        super().close()
