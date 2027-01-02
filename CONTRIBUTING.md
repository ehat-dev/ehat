# Contributing to ehat

Use the [architecture guide](ARCHITECTURE.md) to find the component that owns your change, and its tests.

## Set up

1. Install Python 3.15.
2. Install [Hatch](https://github.com/pypa/hatch) with `make install-hatch`. It creates the test environments when you
   first use them.
3. Install Docker if you want to run the PostgreSQL or ClickHouse tests. See
   [local-data-warehouses](local-data-warehouses/README.md).

Run all commands from the root of the repository.

## Test

| To run | Use |
| --- | --- |
| All tests except the slow ones, on DuckDB | `make test` |
| All tests | `make test-include-slow` |
| One file | `hatch run dev-env:pytest <path>` |
| Tests on another engine | `make test-<engine>`, with `EHAT_SQL_ENGINE_URL` and `EHAT_SQL_ENGINE_PASSWORD` set |
| Black, Ruff and mypy | `make lint` |

Some tests compare their output with a saved snapshot. If a change to a snapshot is intended, rerun the test with
`--overwrite-snapshots` and check the difference. Don't edit snapshots by hand. SQL engines have separate snapshots, and
`make regenerate-test-snapshots ENGINE=<engine>` updates one engine.

Pull requests aren't tested on BigQuery and Snowflake, because those cost money. `main` is tested on BigQuery each day and
on Snowflake each week. Maintainers can also start a run: open "BigQuery and Snowflake Tests" in the Actions tab, select
"Run workflow" on `main`, and choose all or some of the tests. BigQuery has a limit of about one run of all tests per day.

To run them with your own account, set `EHAT_SQL_ENGINE_PASSWORD` to the JSON key of a service account for BigQuery, or to
the Base64 text of an unencrypted private key for Snowflake.

The query tests in [tests_ehat/integration/test_cases](tests_ehat/integration/test_cases/) compare the result of a query
with the result of handwritten SQL on the same [test data](tests_ehat/fixtures/source_table_snapshots/).

### End-to-end tests

[tests_ehat/sf_civic](tests_ehat/sf_civic/) tests ehat against a realistic project, the [SF Civic example](examples/sf_civic/README.md).

- `expected_results.yaml` lists queries and the rows they must return for the made-up rows in `tables/`. To add a case,
  work out the rows yourself or with separate SQL. Don't copy them from ehat's output.
- CI runs the queries on DuckDB, PostgreSQL, ClickHouse and Spark (for Databricks). If an engine can't compute a metric, ehat must refuse it.
- Every metric and saved query must compile on all seven engines, apart from listed exceptions.
- `metricflow_v2_differences.yaml` lists where MetricFlow v2 returns something else for the same query, and why.

After adding a case or changing a definition, update the files that come from them. This needs [uv](https://docs.astral.sh/uv/):

```bash
(cd examples/sf_civic && uv run dbt parse --project-dir dbt_project --profiles-dir dbt_project --target duckdb && uv run python scripts/export_semantic_manifest.py)
uv run --project examples/sf_civic/metricflow_v2 python examples/sf_civic/metricflow_v2/compile_cases.py
```

## Open a pull request

- Do one thing in each pull request.
- Include tests for new behavior and fixes.
- Add a line to the first section of [CHANGELOG.md](CHANGELOG.md) if the change affects users.
- Run `make lint` first.
