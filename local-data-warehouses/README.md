# Local Data Warehouses

This folder includes utilities to run data warehouses for local development. See the [Contributing guide](../CONTRIBUTING.md)
to ensure your environment is setup properly.

## DuckDB

By default, tests will run with DuckDB.

## PostgreSQL

We assume that you have PostgreSQL and Docker installed in your environment.

In a separate terminal window, run PostgreSQL in the background. Note - you MUST have Docker running on localhost in order for the PostgreSQL container to spin up.

```sh
make postgres
```

Then, when running `pytest`, ensure that `MF_SQL_ENGINE_URL` and `MF_SQL_ENGINE_PASSWORD` are setup
to access the PostgreSQL instance.

```sh
export MF_SQL_ENGINE_URL="postgresql://metricflow@localhost:5432/metricflow"
export MF_SQL_ENGINE_PASSWORD="metricflowing"

poetry run pytest tests/
```

## ClickHouse

ClickHouse support is **experimental**. Compiled SQL carries `SETTINGS join_use_nulls = 1`
so unmatched outer-join cells are SQL NULL rather than ClickHouse's type defaults (`0`, `''`).
`FINAL` for ReplacingMergeTree tables is not emitted, and the engine is not wired into the
hosted Semantic Layer.

We assume that you have Docker installed in your environment.

In a separate terminal window, run ClickHouse in the background. Note - you MUST have Docker running on localhost in order for the ClickHouse container to spin up.

```sh
make clickhouse
```

Then run the ClickHouse suite:

```sh
export MF_SQL_ENGINE_URL="clickhouse://metricflow@localhost:8123/metricflow"
export MF_SQL_ENGINE_PASSWORD="metricflowing"

make test-clickhouse
```

The Hatch environment uses these values when present and otherwise defaults to
`localhost:8123` with the password `metricflowing`.

The ClickHouse container exposes:

- Port 8123: HTTP interface
- Port 9000: Native protocol interface

Default credentials:

- Database: `metricflow`
- User: `metricflow`
- Password: `metricflowing`
