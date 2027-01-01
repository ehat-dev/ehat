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

## Filter by rows in another table

An order can have many tags. Joining them would count an order once per tag, so `order__tag_name` can't be used like a
normal field. Use `EXISTS` in a filter instead:

```
EXISTS(order__tags WHERE tag_name = 'gift')
```

This is true if the order has at least one tag that meets the whole condition. An order with three gift tags counts once.
Everything else is normal SQL, so `NOT`, `AND`, `OR` and `CASE` work, also with other fields:

| Orders that | Filter |
| --- | --- |
| have a gift tag | `EXISTS(order__tags WHERE tag_name = 'gift')` |
| don't have a gift tag, or have no tags | `NOT EXISTS(order__tags WHERE tag_name = 'gift')` |
| have a tag other than gift | `EXISTS(order__tags WHERE tag_name <> 'gift')` |
| have only gift tags | `EXISTS(order__tags) AND NOT EXISTS(order__tags WHERE tag_name <> 'gift' OR tag_name IS NULL)` |
| have no tags | `NOT EXISTS(order__tags)` |
| have a tag that is both gift and heavy | `EXISTS(order__tags WHERE tag_name = 'gift' AND weight > 2)` |
| have a gift tag and a sale tag | `EXISTS(order__tags WHERE tag_name = 'gift') AND EXISTS(order__tags WHERE tag_name = 'sale')` |
| have a gift tag or are open | `EXISTS(order__tags WHERE tag_name = 'gift') OR {{ Dimension('order__status') }} = 'open'` |

`order__tags` is the entity `order`, and the name of the rows that belong to it. A model with the foreign entity `order`
has such rows. They're called by the name of the model, or by `related_name`:

```yaml
semantic_model:
  name: order_tags
  entities:
    - {name: order, type: foreign, expr: order_id, related_name: tags}
    - {name: product, type: foreign, expr: product_id}
```

A model can also link to itself. With `{name: employee, role: manager, type: foreign, related_name: reports}` in
`employees`, `EXISTS(employee__reports)` is for managers with at least one report.

If a model links to the same entity twice, such as the buyer and the seller of a sale, each link needs its own
`related_name`.

In the condition, write the fields of a tag by their name, without braces. Fields of a model that the tag links to work
too, such as `product__category`. Other names are an error that lists the fields, so a condition can't compare a tag with a
field of its order. The time range of a query is about the metric, and not about the tags.

`EhatEngine.list_collections(metric_names)` returns the names and fields that can be used. Not available: models with
validity windows or partitions, and an `EXISTS` in another one. `EXISTS (SELECT ...)` goes to the warehouse unchanged.

To filter by a number of rows, use a metric: `{{ Metric('tag_count', ['order']) }} >= 3`.

## Use one row of another table

An order can have many shipments, but only one latest shipment. With `pick_one`, its fields work like the ones of the
order, for grouping and in filters:

```yaml
semantic_model:
  name: shipments
  entities:
    - {name: shipment, type: primary, expr: shipment_id}
    - name: order
      type: foreign
      expr: order_id
      pick_one:
        - {name: latest_shipment, max_by: shipped_at}
        - {name: first_heavy_shipment, min_by: shipped_at, where: weight_class = 'heavy'}
```

| To get | Use |
| --- | --- |
| revenue by the status of the latest shipment | `order__latest_shipment__status` as a group-by |
| orders where the latest shipment got lost | `{{ Dimension('order__latest_shipment__status') }} = 'lost'` |
| orders where any shipment got lost | `EXISTS(order__shipments WHERE status = 'lost')` |
| orders without a shipment | `NOT EXISTS(order__shipments)` |

The row with the highest `max_by` or the lowest `min_by` is picked, out of those that meet `where`. In `where`, a time
field has its granularity from the model, as in `EXISTS`, while `max_by` and `min_by` use the full time. A row without a
value is only picked if there is no other one. If two rows have the same value, the one with the higher key is picked for
`max_by`, and the one with the lower key for `min_by`. An order without such a row has NULL in all fields, so
`<> 'lost'` leaves it out.

**The pick is always from the whole table.** In a report for January, an order that was returned in February has the status
`returned`. The dates and filters of a query don't change which row is picked.

Fields are the dimensions and entities of the model. Use an entity like a dimension, such as
`{{ Dimension('order__latest_shipment__carrier') }}`. If it's for an entity with a role, such as a `buyer` that is a
`user`, the pick works for each entity that joins to `user`.

Not available: fields of a model that the picked row links to, picks that need two joins such as
`item__order__latest_shipment__status`, the latest row as of the date of the metric, and models with validity windows or
partitions.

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
