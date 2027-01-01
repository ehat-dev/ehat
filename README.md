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
pip install "ehat @ git+https://github.com/ehat-dev/ehat.git@<commit>"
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
`employees`, `EXISTS(employee__reports)` is for managers with at least one report. If the table has employees who are their
own manager, they count as their own report. Leave them out with `expr: NULLIF(manager_id, employee_id)`.

If a model links to the same entity twice, such as the buyer and the seller of a sale, each link needs its own
`related_name`.

In the condition, write the fields of a tag by their name, without braces. Fields of a model that the tag links to work
too, such as `product__category`. Other names are an error that lists the fields, so a condition can't compare a tag with a
field of its order. The time range of a query is about the metric, and not about the tags.

`EhatEngine.list_collections(metric_names)` returns the names and fields that can be used. Not available: models with
validity windows or partitions, and an `EXISTS` in another one. `EXISTS (SELECT ...)` goes to the warehouse unchanged.

To filter by a number of rows, use a metric: `{{ Metric('tag_count', ['order']) }} >= 3`.

### Group by it

To compare gift orders with the rest, define a dimension in the model of the orders. `EXISTS` means the same there as in a
filter:

```yaml
semantic_model:
  name: orders
  dimensions:
    - {name: is_gift, type: categorical, expr: "EXISTS(order__tags WHERE tag_name = 'gift')"}
```

`order__is_gift` is always true or false, so it works like any other field, in a group-by and in a filter, and the groups add
up to the total. It's false for a row without an order, such as an item that was sold without one. That's the same as in a
filter: `NOT order__is_gift` keeps that item, like `NOT EXISTS(...)`.

`EXISTS` can also be a part of the `expr`, such as
`CASE WHEN EXISTS(order__tags WHERE tag_name = 'gift') THEN 'gift' ELSE 'other' END`. Outside of the parentheses, the `expr`
has the columns of the table, as always. If it depends on nothing but `EXISTS(...)`, it has a value without an order too,
`other` in this case. If it uses anything else, such as `ELSE status`, it's empty without an order, like other fields of the
order. "Nothing but `EXISTS(...)`" allows true, false, text in single quotes, numbers, minus, comparisons, `AND`, `OR`, `NOT`, and
`CASE` with an `ELSE`. A function or a name isn't allowed.

`EXISTS` has to start with an entity of the model. It can't be in the `expr` of entities, time dimensions, measures or
metrics. For those, use the dimension in a filter. Mistakes are found when the engine is created.

## Use one row of another table

An order can have many shipments. For the status of the latest one, define a dimension in the model of the orders:

```yaml
semantic_model:
  name: orders
  dimensions:
    - {name: latest_shipment_status, type: categorical, expr: "MAX_BY(order__shipments.status, shipped_at)"}
    - {name: main_contact_name, type: categorical, expr: "MAX_BY(order__contacts.name, added_at WHERE is_primary)"}
```

`order__latest_shipment_status` is the status of the shipment with the highest `shipped_at`. It works like any other field,
in a group-by and in a filter. Each order still counts once. `MIN_BY` uses the lowest value instead.

`order__shipments` and the condition are the same as in `EXISTS`. The fields of a shipment are written by their name, also
those one link further, such as `MAX_BY(order__shipments.carrier__name, shipped_at)`.

- The shipment is chosen first, and then the field is read. If the latest shipment has no status, the value is empty, and not
  the status of an older one. The `MAX_BY` of some warehouses does that differently.
- If two shipments have the same `shipped_at`, the one with the higher key is used, and for `MIN_BY` the lower one. The key is
  the primary entity, or the unique ones. A unique entity that is used as the key needs a value in every row, or ties can have
  any result. A shipment without a `shipped_at` is only used if there is no other.
- The value is empty for an order without a matching shipment.
- The shipment is chosen from the whole table, so the dates and filters of a query don't change it.

It can be a part of the `expr`, such as `COALESCE(MAX_BY(order__shipments.status, shipped_at), 'not shipped')`, also next to
an `EXISTS`. An item without an order has no value for it, so that isn't `not shipped`.

ehat only reads `MAX_BY(entity__name.field, ...)`. Any other, such as `MAX_BY(a, b)`, goes to the warehouse unchanged. Not
available: `MAX_BY` directly in a filter, a metric, or the `expr` of a time dimension, several fields to order by, and models
with validity windows or partitions.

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
