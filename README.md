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
normal field. Use `EXISTS` in a filter instead, or [`EACH`](#group-by-rows-in-another-table) in a group-by:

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

Fields are the dimensions and entities of the model, also in `where`, `max_by` and `min_by`. That includes dimensions that
are defined with an `EXISTS`, such as `order__latest_shipment__is_damaged` for `EXISTS(shipment__damages)`. Use an entity
like a dimension, such as `{{ Dimension('order__latest_shipment__carrier') }}`. If the pick is for an entity with a role,
such as a `buyer` that is a `user`, it works for each entity that joins to `user`.

Not available: fields of a model that the picked row links to, picks that need two joins such as
`item__order__latest_shipment__status`, the latest row as of the date of the metric, and models with validity windows or
partitions.

## Group by rows in another table

There are two ways. A dimension such as `is_gift` splits the orders into two groups that add up to the total, and `EACH` has a
row for each tag, where an order can be in many of them.

### Compare gift orders with the rest

Define a dimension in the model of the orders. `EXISTS` means the same there as in a filter:

```yaml
semantic_model:
  name: orders
  dimensions:
    - {name: is_gift, type: categorical, expr: "EXISTS(order__tags WHERE tag_name = 'gift')"}
```

`order__is_gift` is true or false for each order, so it works like any other field, in a group-by and in a filter, and the
groups add up to the total. `EXISTS` can also be a part of the `expr`, such as
`CASE WHEN EXISTS(order__tags WHERE tag_name = 'gift') THEN 'gift' ELSE status END`. Outside of the parentheses, the `expr`
has the columns of the table, as always.

`EXISTS` has to start with an entity of the model. It can't be in the `expr` of entities, time dimensions, measures or
metrics. For those, use the dimension in a filter. Mistakes are found when the engine is created.

### One row for each tag

For the revenue of the orders with each tag, use `EACH` in the group-by. It needs nothing in the manifest:

```python
engine.query(EhatQueryRequest.create(metric_names=["revenue"], group_by_names=["EACH(order__tags.tag_name)"]))
```

| each_order__tags__tag_name | revenue |
| --- | --- |
| gift | 30 |
| sale | 60 |
| NULL | 240 |

- The row for `gift` is the same query with the filter `EXISTS(order__tags WHERE tag_name = 'gift')`. An order with three
  gift tags counts once.
- The row with NULL has the orders that are in no other row. They have no tags, or only tags without a name.

A metric that fills missing dates works as in other group-bys: a tag has no row for a date without orders with that tag, and
a date without any orders is 0 in the row with NULL.

An order with a gift tag and a sale tag is in both rows, so **the rows can add up to more than the total**. Here, they're
330 and the total is 310. `overlapping_group_by` in the result is the name of this column, so that an app knows not to show
the rows as parts of a whole.

To use only some of the tags, add a condition: `EACH(order__tags.tag_name WHERE weight > 2)`. It works like the one in
`EXISTS`. Orders without such a tag are in the row with NULL. A filter of the query is different, as it selects orders: with
`EXISTS(order__tags WHERE tag_name = 'gift')`, the result still has a row for the other tags of these orders.

`EACH` works together with other group-bys, several metrics and in saved queries. To order by it, repeat it in the order-by,
such as `-EACH(order__tags.tag_name)`. `list_collections` returns the fields that can be used.

A query can have one `EACH`, and it can't group by a date of the tags yet. Every metric needs the order, and can't be about
the tags themselves. Group the number of tags by `tag__tag_name`, in a separate query.

### Split an amount instead

If a deal has two owners, `EACH` counts the full amount for both. To give each of them a share, the shares have to be data.
Make a table with one row for each owner of a deal, and a row without an owner for what's left:

```yaml
semantic_model:
  name: deal_shares
  defaults: {agg_time_dimension: closed_at}
  entities:
    - {name: deal_share, type: primary, expr: id}
    - {name: deal, type: foreign, expr: deal_id}
  measures:
    - {name: allocated_amount, agg: sum, create_metric: true}
  dimensions:
    - {name: person, type: categorical}
    - {name: closed_at, type: time, type_params: {time_granularity: day}}
```

`allocated_amount` by `deal_share__person` adds up to the total.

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
