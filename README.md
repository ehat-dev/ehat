<img src="assets/icon.svg" alt="ehat icon" width="96">

# ehat

**ehat is a package aimed at bringing residual denormalization to 0.**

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

## Filter by a child model

An order can have many tags. If `orders` has the primary (or unique) entity `order`, and `order_tags` has the foreign
entity `order`, a metric of `orders` can be filtered by the dimensions of `order_tags`:

```
{{ Dimension('order__tag_name') }} = 'gift'
```

This keeps the orders that have a matching tag, using `EXISTS` (or `SEMI JOIN` in DuckDB and Databricks). An order with
three such tags still counts once. Grouping by `order__tag_name` is an error, as it would count that order three times.

- **One filter is about one tag.** `tag_name = 'gift' AND weight > 2` needs a single tag with both. As two separate
  filters, two different tags can match.
- **`!=` and `NOT` are about a tag too.** `tag_name != 'gift'` keeps orders that have some tag other than `gift`, even if
  they also have a `gift` tag. It doesn't mean "orders without a `gift` tag", and there is no filter for that yet.
- **Orders without tags never match**, not even with `tag_name IS NULL`.
- **Don't mix models in one filter.** A filter with `order__tag_name` can't also have `order__status` or a dimension of
  another child model. That's an error, also if `order__status` is written without a template. Use separate filters,
  which are combined with `AND`. SQL that ehat can't parse to check this is an error too.
- A dimension that can be reached with a normal join takes precedence over one with the same name in a child model. A name
  that's in two child models is an error.
- Only direct children of the metric's model work. Not available: entities and custom time grains of the child, children
  with a validity window, and children that have a partition column in common with the metric's model.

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
