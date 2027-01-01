from __future__ import annotations

import datetime
import logging
import re
import time
from typing import Optional

from ehat_semantics.sql.sql_table import SqlTable
from ehat_semantics.toolkit.ehat_logging.lazy_formattable import LazyFormat
from sqlalchemy import text as sa_text

from ehat.data_table.ehat_column import ColumnDescription
from ehat.data_table.ehat_table import EhatDataTable
from ehat.protocols.sql_client import SqlEngine
from tests_ehat.fixtures.sql_clients.sqlalchemy_client import SqlAlchemyBasedSqlClient

logger = logging.getLogger(__name__)


class SqlAlchemyDDLSqlClient(SqlAlchemyBasedSqlClient):
    """SqlAlchemy-based client with DDL methods for test fixtures."""

    def create_table_from_data_table(
        self,
        sql_table: SqlTable,
        df: EhatDataTable,
        chunk_size: Optional[int] = None,
    ) -> None:
        """Create table and populate with data.

        Strategy:
        1. Create table with typed columns
        2. Insert data in chunks using executemany for efficiency
        """
        logger.debug(LazyFormat(lambda: f"Creating table '{sql_table.sql}' from DataTable with {df.row_count} row(s)"))
        start_time = time.perf_counter()

        # Build CREATE TABLE statement
        column_defs = []
        for column_index, col_desc in enumerate(df.column_descriptions):
            sql_type = self._get_sql_type(col_desc)
            if self.sql_engine_type is SqlEngine.CLICKHOUSE:
                # Only allow NULL in columns that have one, as in most real tables. Functions such as `SUM` act
                # differently for the other columns.
                sql_type = re.sub(r"^Nullable\((.*)\)$", r"\1", sql_type)
                if any(row[column_index] is None for row in df.rows):
                    sql_type = f"Nullable({sql_type})"
            column_defs.append(f"{col_desc.column_name} {sql_type}")

        create_stmt = f"CREATE TABLE IF NOT EXISTS {sql_table.sql} ({', '.join(column_defs)})"
        if self.sql_engine_type is SqlEngine.CLICKHOUSE:
            # ClickHouse requires an engine. Test tables have no sort key.
            create_stmt = (
                f"CREATE TABLE IF NOT EXISTS {sql_table.sql} ({', '.join(column_defs)}) "
                "ENGINE = MergeTree ORDER BY tuple()"
            )

        # Execute CREATE TABLE
        self.execute(create_stmt)

        # Insert data
        if df.row_count > 0:
            self._insert_data_into_table(sql_table, df, chunk_size)

        logger.debug(LazyFormat(lambda: f"Created table '{sql_table.sql}' in {time.perf_counter() - start_time:.2f}s"))

    def _insert_data_into_table(
        self,
        sql_table: SqlTable,
        df: EhatDataTable,
        chunk_size: Optional[int] = None,
    ) -> None:
        """Insert data using batch INSERT statements."""
        chunk_size = chunk_size or 1000

        with self._engine.connect() as conn:
            values_list = []

            for row in df.rows:
                cells = []
                for cell in row:
                    if cell is None:
                        cells.append("null")
                    elif isinstance(cell, bool):
                        # bool is a subclass of int; handle before the generic numeric path.
                        if self.sql_engine_type is SqlEngine.CLICKHOUSE:
                            cells.append("true" if cell else "false")
                        else:
                            cells.append(str(cell))
                    elif isinstance(cell, str):
                        # Escape and quote strings
                        escaped = self._quote_escape_value(str(cell))
                        cells.append(f"'{escaped}'")
                    elif isinstance(cell, datetime.datetime):
                        # Escape and quote timestamps
                        escaped = self._quote_escape_value(str(cell))
                        cells.append(f"'{escaped}'")
                    else:
                        cells.append(str(cell))

                values_list.append(f"({', '.join(cells)})")

                # Insert in chunks
                if len(values_list) >= chunk_size:
                    values_str = ",\n".join(values_list)
                    conn.execute(sa_text(f"INSERT INTO {sql_table.sql} VALUES {values_str}"))
                    values_list = []

            # Insert remaining rows
            if values_list:
                values_str = ",\n".join(values_list)
                conn.execute(sa_text(f"INSERT INTO {sql_table.sql} VALUES {values_str}"))

            # Commit all inserts
            conn.commit()

    def _get_sql_type(self, column_description: ColumnDescription) -> str:
        """Get engine-specific SQL type for a column."""
        column_type = column_description.column_type

        if column_type is str:
            if self.sql_engine_type is SqlEngine.CLICKHOUSE:
                return "String"
            if self.sql_engine_type in (SqlEngine.DATABRICKS, SqlEngine.BIGQUERY):
                return "string"
            return "text"
        elif column_type is bool:
            if self.sql_engine_type is SqlEngine.CLICKHOUSE:
                return "Bool"
            return "boolean"
        elif column_type is int:
            if self.sql_engine_type is SqlEngine.CLICKHOUSE:
                return "Int64"
            return "bigint"
        elif column_type is float:
            return self._sql_plan_renderer.expr_renderer.double_data_type
        elif column_type is datetime.datetime:
            return self._sql_plan_renderer.expr_renderer.timestamp_data_type
        else:
            raise ValueError(f"Unexpected column type: {column_type}")

    def _quote_escape_value(self, value: str) -> str:
        """Escape quotes in string values."""
        if self.sql_engine_type in (SqlEngine.DATABRICKS, SqlEngine.BIGQUERY):
            return value.replace("'", "\\'")
        return value.replace("'", "''")

    def create_schema(self, schema_name: str) -> None:
        """Create schema if it doesn't exist."""
        if self.sql_engine_type is SqlEngine.CLICKHOUSE:
            self.execute(f"CREATE DATABASE IF NOT EXISTS {schema_name}")
            return
        self.execute(f"CREATE SCHEMA IF NOT EXISTS {schema_name}")

    def drop_schema(self, schema_name: str, cascade: bool = True) -> None:
        """Drop schema if it exists."""
        cascade_clause = " CASCADE" if cascade else ""
        if self.sql_engine_type is SqlEngine.CLICKHOUSE:
            # DROP DATABASE always removes its tables; there is no CASCADE keyword.
            self.execute(f"DROP DATABASE IF EXISTS {schema_name}")
            return
        self.execute(f"DROP SCHEMA IF EXISTS {schema_name}{cascade_clause}")
