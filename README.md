# ehat (Residual)

**ehat (Residual) is a package aimed at bringing residual denormalization to 0.**

It is a trimmed fork of [MetricFlow](https://github.com/dbt-labs/metricflow) that writes better, faster and more accurate
SQL, designed for dynamic querying from agents.

In statistics, *ê* ("e-hat") is the residual: what is left over. Here, that is the wide, pre-joined tables that teams
still build because the SQL generated from their models is too slow or can't be trusted. An agent can ask for any metric
by any dimension, so nobody can build those tables in advance. The better the generated SQL, the fewer of them are left.

## What it does

A semantic manifest and a metric query go in, and SQL for the chosen engine comes out. ehat reads the same metric
definitions as MetricFlow: the manifest that dbt generates (`target/semantic_manifest.json`), or MetricFlow YAML.

It writes SQL for BigQuery, ClickHouse, Databricks, DuckDB, PostgreSQL, Redshift and Snowflake.

## How it differs from MetricFlow

- **More accurate:** fixes for queries that returned wrong numbers or failed, such as time offsets, date ranges, rolling
  totals and conversion metrics. The [changelog](CHANGELOG.md) lists each one.
- **Faster:** optional optimizers, such as one that adds up each day once in rolling metrics.
- **Smaller:** only the compiler is left. The dbt command line, warehouse adapters, telemetry and release tooling are gone.

The packages have new names, so ehat and MetricFlow can be installed side by side to compare their results.

## Use it

ehat needs Python 3.15 and isn't on PyPI yet. Install it from a commit:

```sh
pip install "ehat @ git+https://github.com/nhandel/ehat.git@<commit>"
```

To see how a query is compiled, start with [`EhatEngine.explain`](ehat/engine/ehat_engine.py). It needs a
[`SqlClient`](ehat/protocols/sql_client.py) to choose the SQL dialect. Only `EhatEngine.query` runs SQL.

### Choose the date for each metric

`metric_time` is a metric's `agg_time_dimension` unless the query names another time dimension from its semantic model:

```python
EhatQueryRequest.create(
    metrics=(
        MetricParameter("revenue", time_dimension="shipped_at"),
        MetricParameter("refunds", time_dimension="refunded_at"),
    ),
    group_by_names=("metric_time__month",),
)
```

The date applies to everything that uses `metric_time`: grouping, filters, time ranges, rolling windows and offsets.

- A ratio, derived or cumulative metric passes it to all of its inputs, so each input's semantic model needs a time
  dimension with that name.
- To use a metric more than once with different dates, give each one an `alias`.
- Conversion metrics can't use another date, because the date also decides which events match.

## Work on it

[ARCHITECTURE.md](ARCHITECTURE.md) shows where a change belongs. [CONTRIBUTING.md](CONTRIBUTING.md) covers setup and
tests.

## License and credit

ehat is built on [MetricFlow](https://github.com/dbt-labs/metricflow) by [dbt Labs](https://www.getdbt.com/) and its
contributors, forked at commit
[`4dd212bd`](https://github.com/dbt-labs/metricflow/commit/4dd212bdeac462b70c968410666d0f3ffc815ce8). Both are under the
[Apache 2.0 license](LICENSE). ehat is not affiliated with or endorsed by dbt Labs. See [NOTICE](NOTICE) and
[ATTRIBUTION.md](ATTRIBUTION.md).

MetricFlow versions before 0.209.0 were released under other licenses (Affero GPL up to 0.140.0, then BSL). ehat was
forked after the change to Apache 2.0.
