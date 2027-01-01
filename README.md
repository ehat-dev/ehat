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

Compile a query to SQL. This doesn't need a connection to a warehouse:

```python
from pathlib import Path

from ehat import EhatCompiler

compiler = EhatCompiler.from_manifest_json(Path("target/semantic_manifest.json").read_text(), "duckdb")
result = compiler.compile(["revenue"], group_by=["metric_time__month"], where=["{{ Dimension('user__country') }} = 'US'"])
print(result.sql)
```

[`EhatCompiler`](ehat/compiler.py) also validates a manifest, lists its names and saved queries, and returns the tables
that a query reads. To run the SQL too, use [`EhatEngine.query`](ehat/engine/ehat_engine.py) with a
[`SqlClient`](ehat/protocols/sql_client.py) for your warehouse.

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

## Group by rows in another table

There are two ways. A dimension such as `is_gift` splits the orders into two groups that add up to the total, and `EACH` has a
row for each tag, where an order can be in many of them.

### Compare gift orders with the rest

Define a dimension with a lookup in the model of the orders. `exists` and `where` mean the same as in a filter with `EXISTS`:

```yaml
semantic_model:
  name: orders
  dimensions:
    - name: is_gift
      type: categorical
      lookups:
        - {name: has_gift, exists: order__tags, where: "tag_name = 'gift'"}
      expr: has_gift
```

`order__is_gift` is always true or false, so it works like any other field, in a group-by and in a filter, and the groups add
up to the total. See [the next section](#use-other-tables-in-a-dimension) for what else lookups can do.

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
- The row with NULL has the orders that are in no other row. They have no tags, or only tags without a name. A row without
  an order is there too, such as an item that was sold without one.

A metric that fills missing dates works as in other group-bys: a tag has no row for a date without orders with that tag, and
a date without any orders is 0 in the row with NULL.

An order with a gift tag and a sale tag is in both rows, so **the rows can add up to more than the total**. Here, they're
330 and the total is 310. `overlapping_group_bys` in the result has the names of these columns, so that an app knows not to
show the rows as parts of a whole. It's empty if nothing can overlap.

To use only some of the tags, add a condition: `EACH(order__tags.tag_name WHERE weight > 2)`. It works like the one in
`EXISTS`. Orders without such a tag are in the row with NULL. A filter of the query is different, as it selects orders: with
`EXISTS(order__tags WHERE tag_name = 'gift')`, the result still has a row for the other tags of these orders.

The fields are the same as in `EXISTS`, so those of models with validity windows or partitions aren't available.

`EACH` works together with other group-bys, several metrics and in saved queries. To order by it, repeat it in the order-by,
such as `-EACH(order__tags.tag_name)`.

`list_group_bys(metric_names)` also returns the `EACH(...)` that these metrics can use. The name is the text for the query, and
`groups_can_overlap` is true for those.

It can't group by a date of the tags yet. Every metric needs the order, and can't be about the tags themselves. Group the
number of tags by `tag__tag_name`, in a separate query.

### More than one `EACH`

With two tables, there's a row for each combination that an order has, and the order counts once in each:

```
EACH(order__tags.tag_name), EACH(order__items.product__category)
```

The row for `gift` and `toys` is the same query with both filters: `EXISTS(order__tags WHERE tag_name = 'gift')` and
`EXISTS(order__items WHERE product__category = 'toys')`. NULL in one column means that the order has no value there.

Two fields of the same table are about the same tag:

```
EACH(order__tags.tag_name), EACH(order__tags.color)
```

The row for `gift` and `red` has the orders with a red gift tag: `EXISTS(order__tags WHERE tag_name = 'gift' AND color = 'red')`.
An order with a blue gift tag and a red sale tag isn't in it.

This needs the same rows and the same condition. Two paths to the same entity have the same rows, such as
`order__customer__visits` and `tag__order__customer__visits`. The exception is a longer name through a role: use
`buyer__inviter__notes` for both fields, not `buyer__user__inviter__notes` for one of them. Write the condition the same way
each time: `weight > 2` and `2 < weight` are different conditions, and it's an error if two only differ in spaces or in upper
and lower case. This includes texts in quotes, such as `'Gift'` and `'gift'`. With different conditions, the tags can be
different ones, as with two tables.

If a field is used with two conditions, the second column is called `each_order__tags__tag_name__2`. The condition can be left
out in the order-by if only one of them is possible.

PostgreSQL cuts column names after 63 characters, as for any group-by. A long name in `overlapping_group_bys` is then longer
than the column in the result. Two long names that start the same, such as one field with two conditions, are an error there,
or two columns with the same name.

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

## Use other tables in a dimension

A lookup gives each order one value from its related rows. The `expr` uses it by its name, as the `expr` of a derived metric
uses its metrics. Everything else in the `expr` is SQL with the columns of the table, and it goes to the warehouse unchanged.

```yaml
semantic_model:
  name: orders
  dimensions:
    - name: is_kept_promotion
      type: categorical
      lookups:
        - {name: has_promotion, exists: order__tags, where: "tag_name IN ('gift', 'sale')"}
        - {name: has_returned, exists: order__tags, where: "tag_name = 'returned'"}
      expr: has_promotion AND NOT has_returned
    - name: shipping_state
      type: categorical
      lookups:
        - {name: latest_status, rows: order__shipments, field: status, max_by: shipped_at}
      expr: "COALESCE(latest_status, 'not shipped')"
    # Without an `expr`, the lookup with the name of the dimension is the value.
    - name: first_damaged_carrier_country
      type: categorical
      lookups:
        - name: first_damaged_carrier_country
          rows: order__shipments
          field: carrier__country
          min_by: shipped_at
          where: "condition = 'damaged'"
```

There are two kinds:

- `exists` is true if there's a row, and false otherwise. It's never empty.
- `rows`, `field` and `max_by` or `min_by` pick the row with the highest or lowest value, and read the field of that row. If
  the latest shipment has no status, the value is empty, and not the status of an older one. If two shipments have the same
  time, the one with the higher key is picked for `max_by`, and the one with the lower key for `min_by`. A shipment without a
  time is only picked if there's no other.

`where` and the fields work as in the condition of [`EXISTS`](#filter-by-rows-in-another-table), so a field can also be from a
model that the row links to. A lookup gives one value per row, and it's the value now, also for orders from years ago. To
count or sum rows, use a metric. To get one result row per value, use [`EACH`](#one-row-for-each-tag).

An item that was sold without an order has no lookups. If the `expr` uses only `exists` lookups and constants, all of them
are false for that item: it isn't a gift, as with `NOT EXISTS(...)` in a filter. Constants are true, false, text in single
quotes and numbers, also with minus, comparisons, `AND`, `OR`, `NOT` and a `CASE` with an `ELSE`. With anything else, such as
`ELSE status` or `latest_status`, the dimension is empty for that item, like other fields of the order.

Mistakes are found when the engine is created:

- A name can only mean one thing in a model. No other dimension, entity, measure or metric of the model can have the name of
  a lookup, or use it in its `expr`. Two dimensions can use the same lookup if both define it in the same way. They share the
  join.
- A lookup with the name of its dimension is the value of the dimension, so the `expr` has to be left out.
- The `expr` has to use each lookup, and the lookup has to start with an entity of the model.
- Entities, time dimensions, measures and metrics can't have lookups. Use the dimension in a filter for those.
- Models with validity windows or partitions aren't available. For `max_by` and `min_by`, the other model needs a primary or
  unique entity.

If the table has a column with the name of a lookup, and no element of the manifest uses it, the warehouse says that the name
is ambiguous. Give the lookup another name. In ClickHouse, a filter that combines a `max_by` or `min_by` lookup with a date
fails for some metrics that fill missing dates, as ClickHouse doesn't support that query.

The other tables are only read for queries that use the dimension.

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
