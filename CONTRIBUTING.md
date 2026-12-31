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

The query tests in [tests_ehat/integration/test_cases](tests_ehat/integration/test_cases/) compare the result of a query
with the result of handwritten SQL on the same [test data](tests_ehat/fixtures/source_table_snapshots/).

## Open a pull request

- Do one thing in each pull request.
- Include tests for new behavior and fixes.
- Add a line to the first section of [CHANGELOG.md](CHANGELOG.md) if the change affects users.
- Run `make lint` first.
