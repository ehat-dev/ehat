"""Tests categorical dimensions that are defined with a lookup that has `max_by` or `min_by`.

The main tables in `_TABLES`:

    order  customer  amount  shipments (ID, status, shipped_at)
    1      c1        10      (11, delivered, 01-05 17:00) (12, lost, 01-05 09:00)
    2      c1        20      (13, delivered, 01-06) (14, lost, 01-06)
    3      c2        40      (15, pending, NULL) (16, delivered, 01-07)
    4      c2        80
    5      c2        160     (18, delivered, 01-05) (19, NULL, 01-08)

So the latest shipments are 11 (by the time, as the day is the same), 14 (the higher ID, as the time is the same), 16 (the
other one has no time) and 19 (which has no status).
"""

from __future__ import annotations

import datetime
import logging
import re
from collections.abc import Iterator, Mapping, Sequence

import pytest
from ehat_semantics.errors.error_classes import (
    SemanticManifestConfigurationError,
    UnableToSatisfyQueryError,
)
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration

from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from ehat.protocols.sql_client import SqlClient, SqlEngine
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from ehat.sql.render.big_query import BigQuerySqlPlanRenderer
from ehat.sql.render.clickhouse import ClickHouseSqlPlanRenderer
from ehat.sql.render.databricks import DatabricksSqlPlanRenderer
from ehat.sql.render.duckdb_renderer import DuckDbSqlPlanRenderer
from ehat.sql.render.postgres import PostgresSQLSqlPlanRenderer
from ehat.sql.render.redshift import RedshiftSqlPlanRenderer
from ehat.sql.render.snowflake import SnowflakeSqlPlanRenderer
from ehat.sql.render.sql_plan_renderer import DefaultSqlPlanRenderer
from tests_ehat.integration.query_output.test_exists_filters import _check_rows, _Row
from tests_ehat.integration.query_output.test_exists_filters_with_roles import _YAML as ROLES_YAML
from tests_ehat.integration.query_output.test_exists_filters_with_roles import _create_engine
from tests_ehat.integration.query_output.test_exists_filters_with_roles import engine as engine_with_roles  # noqa: F401
from tests_ehat.integration.query_output.test_exists_lookups import fail_if_an_optimizer_fails  # noqa: F401

logger = logging.getLogger(__name__)

_TABLES: Mapping[str, str] = {
    "shipments": """(shipment_id, order_id, status, shipped_at, weight, carrier_id) AS (VALUES
        (11, 1, 'delivered', TIMESTAMP '2020-01-05 17:00', 1, 'slow'),
        (12, 1, 'lost', TIMESTAMP '2020-01-05 09:00', 9, 'fast'),
        (13, 2, 'delivered', TIMESTAMP '2020-01-06', 1, 'fast'),
        (14, 2, 'lost', TIMESTAMP '2020-01-06', 9, 'fast'),
        (15, 3, 'pending', NULL, 9, 'fast'),
        (16, 3, 'delivered', TIMESTAMP '2020-01-07', 1, 'slow'),
        (17, NULL, 'lost', TIMESTAMP '2020-01-08', 1, 'slow'),
        (18, 5, 'delivered', TIMESTAMP '2020-01-05', 1, 'fast'),
        (19, 5, NULL, TIMESTAMP '2020-01-08', 9, NULL))""",
    "orders": """(order_id, customer_id, status, amount, ordered_at) AS (VALUES
        (1, 'c1', 'open', 10, TIMESTAMP '2020-01-01'),
        (2, 'c1', 'open', 20, TIMESTAMP '2020-01-02'),
        (3, 'c2', 'closed', 40, TIMESTAMP '2020-01-02'),
        (4, 'c2', 'open', 80, TIMESTAMP '2020-01-03'),
        (5, 'c2', 'open', 160, TIMESTAMP '2020-01-02'))""",
    "items": """(item_id, order_id, added_at) AS (VALUES
        (1, 1, TIMESTAMP '2020-01-01'), (2, 1, TIMESTAMP '2020-01-01'), (3, 2, TIMESTAMP '2020-01-02'),
        (4, 4, TIMESTAMP '2020-01-03'), (5, NULL, TIMESTAMP '2020-01-03'))""",
    # Both were founded on the same day.
    "carriers": """(carrier_id, country, founded_at) AS (VALUES
        ('fast', 'US', TIMESTAMP '1990-01-01 08:00'), ('slow', 'FR', TIMESTAMP '1990-01-01 09:00'))""",
    "contacts": """(contact_id, customer_id, contact_name, type, added_at) AS (VALUES
        (1, 'c1', 'Ann', 'main', TIMESTAMP '2019-01-01'), (2, 'c1', 'Bob', 'main', TIMESTAMP '2019-06-01'),
        (3, 'c1', 'Cat', 'other', TIMESTAMP '2019-12-01'), (4, 'c2', 'Dan', 'other', TIMESTAMP '2019-01-01'))""",
}

_LATEST_STATUS = "{name: latest_status, rows: order__shipments, field: status, max_by: shipped_at}"
_DIMENSIONS = f"""    - {{name: latest_status, type: categorical, lookups: [{_LATEST_STATUS}]}}
    - name: latest_shipment
      type: categorical
      lookups: [{{name: latest_shipment, rows: Order__Shipments, field: SHIPMENT, max_by: Shipped_At}}]
    - name: latest_carrier
      type: categorical
      lookups: [{{name: latest_carrier, rows: order__shipments, field: carrier, max_by: shipped_at}}]
    - name: latest_country
      type: categorical
      lookups: [{{name: latest_country, rows: order__shipments, field: carrier__country, max_by: shipped_at}}]
    - name: latest_day
      type: categorical
      lookups: [{{name: latest_day, rows: order__shipments, field: shipped_at, max_by: shipped_at}}]
    - name: first_shipment
      type: categorical
      lookups: [{{name: first_shipment, rows: order__shipments, field: shipment, min_by: shipped_at}}]
    - name: heavy_shipment
      type: categorical
      lookups: [{{name: heavy_shipment, rows: order__shipments, field: shipment, max_by: shipped_at, where: is_heavy}}]
    - name: us_shipment
      type: categorical
      lookups:
        - name: us_shipment
          rows: order__shipments
          field: shipment
          max_by: shipped_at
          where: carrier__country = 'US'
    - name: newest_shipment
      type: categorical
      lookups: [{{name: newest_shipment, rows: order__shipments, field: shipment, max_by: shipment}}]
    - name: shipment_of_young_carrier
      type: categorical
      lookups:
        - {{name: shipment_of_young_carrier, rows: order__shipments, field: shipment, max_by: carrier__founded_at}}
    - name: status_or_text
      type: categorical
      lookups: [{{name: status_of_latest, rows: order__shipments, field: status, max_by: shipped_at}}]
      expr: COALESCE(status_of_latest, 'not shipped')
    - name: status_if_lost
      type: categorical
      lookups:
        - {{name: has_lost, exists: order__shipments, where: status = 'lost'}}
        - {{name: status_of_latest, rows: order__shipments, field: status, max_by: shipped_at}}
        - {{name: id_of_first, rows: order__shipments, field: shipment, min_by: shipped_at}}
      expr: CASE WHEN has_lost THEN status_of_latest ELSE status || id_of_first END
    - name: main_contact
      type: categorical
      lookups:
        - name: main_contact
          rows: customer__contacts
          field: contact_name
          max_by: added_at
          where: type = 'main' OR type = 'boss'
    # Reads the orders of the customer to find the rows of the same model.
    - name: latest_order
      type: categorical
      lookups: [{{name: latest_order, rows: customer__orders, field: order, max_by: ordered_at}}]
"""
_MANIFEST_YAML = """
project_configuration:
  time_spines:
    - node_relation: {alias: mf_time_spine, schema_name: $schema}
      primary_column: {name: ds, time_granularity: day}
---
semantic_model:
  name: orders
  node_relation: {schema_name: $schema, alias: mb_orders}
  defaults: {agg_time_dimension: ordered_at}
  entities:
    - {name: order, type: primary, expr: order_id}
    - {name: customer, type: foreign, expr: customer_id}
  measures:
    - {name: orders, expr: "1", agg: sum, create_metric: true}
    - {name: revenue, expr: amount, agg: sum, create_metric: true}
    - {name: average_amount, expr: amount, agg: average, create_metric: true}
    - {name: buyers, expr: customer_id, agg: count_distinct, create_metric: true}
    - name: latest_revenue
      expr: amount
      agg: sum
      create_metric: true
      non_additive_dimension: {name: ordered_at, window_choice: max}
  dimensions:
    - {name: ordered_at, type: time, type_params: {time_granularity: day}}
    - {name: status, type: categorical}
    # The same as `latest_status`, as a column of the table.
    - {name: stored_status, type: categorical}
$dimensions---
semantic_model:
  name: shipments
  node_relation: {schema_name: $schema, alias: mb_shipments}
  defaults: {agg_time_dimension: shipped_at}
  entities:
    - {name: shipment, type: primary, expr: shipment_id}
    - {name: order, type: foreign, expr: order_id}
    - {name: carrier, type: foreign, expr: carrier_id}
  measures:
    - {name: shipments, expr: "1", agg: sum, create_metric: true}
  dimensions:
    - {name: status, type: categorical}
    - {name: shipped_at, type: time, type_params: {time_granularity: day}}
    - {name: is_heavy, type: categorical, expr: weight > 5}
---
semantic_model:
  name: items
  node_relation: {schema_name: $schema, alias: mb_items}
  defaults: {agg_time_dimension: added_at}
  entities:
    - {name: item, type: primary, expr: item_id}
    - {name: order, type: foreign, expr: order_id}
  measures:
    - {name: items, expr: "1", agg: sum, create_metric: true}
  dimensions:
    - {name: added_at, type: time, type_params: {time_granularity: day}}
---
semantic_model:
  name: carriers
  node_relation: {schema_name: $schema, alias: mb_carriers}
  entities: [{name: carrier, type: primary, expr: carrier_id}]
  dimensions:
    - {name: country, type: categorical}
    - {name: founded_at, type: time, type_params: {time_granularity: day}}
---
semantic_model:
  name: contacts
  node_relation: {schema_name: $schema, alias: mb_contacts}
  primary_entity: contact
  entities:
    - {name: contact_number, type: unique, expr: contact_id}
    - {name: customer, type: foreign, expr: customer_id}
  dimensions:
    - {name: contact_name, type: categorical}
    # A SQL word in some engines.
    - {name: type, type: categorical}
    - {name: added_at, type: time, type_params: {time_granularity: day}}
---
semantic_model:
  name: customers
  node_relation: {schema_name: $schema, alias: mb_customers}
  entities: [{name: customer, type: primary, expr: customer_id}]
  dimensions:
    # Uses a field that also has a lookup.
    - name: latest_order_status
      type: categorical
      lookups: [{name: latest_order_status, rows: customer__orders, field: status_or_text, max_by: ordered_at}]
---
metric:
  name: delivered_share
  type: ratio
  type_params:
    numerator: {name: revenue, alias: delivered, filter: "{{ Dimension('order__latest_status') }} = 'delivered'"}
    denominator: {name: revenue}
---
metric:
  name: revenue_change
  type: derived
  type_params:
    expr: revenue - COALESCE(previous_revenue, 0)
    metrics:
      - {name: revenue}
      - {name: revenue, offset_window: 1 day, alias: previous_revenue}
---
metric:
  name: revenue_to_date
  type: cumulative
  type_params: {measure: revenue}
---
metric:
  name: revenue_last_2_days
  type: cumulative
  type_params:
    measure: revenue
    cumulative_type_params: {window: 2 days}
---
metric:
  name: daily_orders
  type: simple
  type_params:
    measure: {name: orders, join_to_timespine: true, fill_nulls_with: 0}
---
metric:
  name: previous_daily_orders
  type: derived
  type_params:
    expr: previous_orders
    metrics:
      - {name: daily_orders, offset_window: 1 day, alias: previous_orders}
---
metric:
  name: ship_rate
  type: conversion
  type_params:
    conversion_type_params:
      base_measure: orders
      conversion_measure: shipments
      entity: order
      window: 7 days
"""
_YAML = _MANIFEST_YAML.replace("$dimensions", _DIMENSIONS)

_STATUS = "{{ Dimension('order__latest_status') }}"
_UNTIL_DAY_4 = "{{ TimeDimension('metric_time', 'day') }} <= '2020-01-04'"


@pytest.fixture(scope="module")
def schema(
    sql_client: SqlClient, create_source_tables: bool, ehat_test_configuration: EhatTestConfiguration
) -> Iterator[str]:
    """The schema with the tables in the description of this file."""
    schema = ehat_test_configuration.ehat_source_schema
    for name, rows in _TABLES.items():
        columns = "*"
        if name == "orders":
            columns += f""", (
                SELECT s.status FROM {schema}.mb_shipments s WHERE s.order_id = source_rows.order_id
                ORDER BY s.shipped_at DESC NULLS LAST, s.shipment_id DESC LIMIT 1
            ) AS stored_status"""
        sql_client.execute(
            f"CREATE TABLE {schema}.mb_{name} AS WITH source_rows {rows} SELECT {columns} FROM source_rows"
        )
    sql_client.execute(f"CREATE TABLE {schema}.mb_customers AS SELECT DISTINCT customer_id FROM {schema}.mb_orders")
    # `_check_rows` runs queries for PostgreSQL, and this is the only function in them that DuckDB doesn't have.
    if sql_client.sql_engine_type is SqlEngine.DUCKDB:
        sql_client.execute("CREATE OR REPLACE MACRO make_interval(days := 0) AS to_days(CAST(days AS INTEGER))")
    yield schema
    for name in (*_TABLES, "customers"):
        sql_client.execute(f"DROP TABLE {schema}.mb_{name}")


@pytest.fixture(scope="module")
def engine(sql_client: SqlClient, schema: str) -> EhatEngine:
    """An engine for the semantic models above."""
    return _create_engine(_YAML, sql_client, schema)


@pytest.mark.parametrize(
    "dimension_name, expected_values",
    (
        # See the description of this file. Order 5 has a shipment with a status, but it isn't the latest one.
        ("latest_status", ("delivered", "lost", "delivered", None, None)),
        ("latest_shipment", (11, 14, 16, None, 19)),
        ("latest_carrier", ("slow", "fast", "slow", None, None)),
        ("latest_country", ("FR", "US", "FR", None, None)),
        # As in all queries, the field has the day.
        ("latest_day", (*(datetime.datetime(2020, 1, day) for day in (5, 6, 7)), None, datetime.datetime(2020, 1, 8))),
        # The lower ID for the same time. No time is still the last choice.
        ("first_shipment", (12, 13, 16, None, 18)),
        # The heavy shipment of order 3 has no time, but there's no other one.
        ("heavy_shipment", (12, 14, 15, None, 19)),
        ("us_shipment", (12, 14, 15, None, 18)),
        ("newest_shipment", (12, 14, 16, None, 19)),
        # The slow carrier is an hour younger. Shipment 19 has no carrier.
        ("shipment_of_young_carrier", (11, 14, 16, None, 18)),
        ("status_or_text", ("delivered", "lost", "delivered", "not shipped", "not shipped")),
        ("status_if_lost", ("delivered", "lost", "closed16", None, "open18")),
        # Cat was added last, but isn't a main contact. Customer c2 has none.
        ("main_contact", ("Bob", "Bob", None, None, None)),
        ("latest_order", (2, 2, 4, 4, 4)),
    ),
)
def test_values(
    engine: EhatEngine, sql_client: SqlClient, dimension_name: str, expected_values: Sequence[object]
) -> None:
    """The value for each order, which is still there once."""
    expected_rows = tuple(
        (order_id, value, amount)
        for order_id, value, amount in zip((1, 2, 3, 4, 5), expected_values, (10, 20, 40, 80, 160), strict=True)
    )
    group_by_names = ("order", f"order__{dimension_name}")
    _check_rows(engine, sql_client, ("revenue",), (), expected_rows, group_by_names)
    _check_rows(engine, sql_client, (), (), tuple(row[:2] for row in expected_rows), group_by_names)


def test_order_by_exists_of_linked_model(sql_client: SqlClient, schema: str) -> None:
    """Shipment 15 of the fast carrier is pending. Shipment 19 has no carrier, so that's false for it, and not NULL."""
    country = "    - {name: country, type: categorical}\n"
    has_pending = """    - name: has_pending
      type: categorical
      lookups: [{name: has_pending, exists: carrier__shipments, where: status = 'pending'}]
"""
    dimension = """    - name: picked
      type: categorical
      lookups: [{name: picked, rows: order__shipments, field: shipment, min_by: carrier__has_pending}]
"""
    yaml = _MANIFEST_YAML.replace("$dimensions", f"{_DIMENSIONS}{dimension}").replace(
        country, f"{country}{has_pending}"
    )
    expected_rows = ((1, 11, 10), (2, 13, 20), (3, 16, 40), (4, None, 80), (5, 19, 160))
    engine = _create_engine(yaml, sql_client, schema)
    _check_rows(engine, sql_client, ("revenue",), (), expected_rows, ("order", "order__picked"))


def test_field_with_similar_name(sql_client: SqlClient, schema: str) -> None:
    """The subqueries have a column `ehat__order`, which isn't this field."""
    is_heavy = "    - {name: is_heavy, type: categorical, expr: weight > 5}\n"
    yaml = _YAML.replace(is_heavy, f"{is_heavy}    - {{name: ehat_order, type: categorical, expr: order_id}}\n")
    expected_rows = (("delivered", 50), ("lost", 20), (None, 240))
    engine = _create_engine(yaml, sql_client, schema)
    _check_rows(engine, sql_client, ("revenue",), (), expected_rows, ("order__latest_status",))


@pytest.mark.duckdb_only
def test_max_by_of_the_warehouse(sql_client: SqlClient, schema: str) -> None:
    """An `expr` goes to the warehouse as it is. The weight of the last shipment is 9. PostgreSQL has no `MAX_BY`."""
    dimension = '    - {name: last_weight, type: categorical, expr: "(SELECT MAX_BY(weight, shipment_id) FROM $schema.mb_shipments)"}'
    engine = _create_engine(_MANIFEST_YAML.replace("$dimensions", f"{_DIMENSIONS}{dimension}\n"), sql_client, schema)
    _check_rows(engine, sql_client, ("revenue",), (), ((9, 310),), ("order__last_weight",))


@pytest.mark.parametrize(
    "metric_names, group_by_names, where, expected_rows",
    (
        (("revenue",), ("order__latest_status",), (), (("delivered", 50), ("lost", 20), (None, 240))),
        (
            ("average_amount", "buyers"),
            ("order__latest_status",),
            (),
            (("delivered", 25, 2), ("lost", 20, 1), (None, 120, 1)),
        ),
        # The last one includes the shipment without an order.
        (
            ("revenue", "shipments"),
            ("order__latest_status",),
            (),
            (("delivered", 50, 4), ("lost", 20, 2), (None, 240, 3)),
        ),
        # Item 4 is from order 4. Item 5 has no order, so it has no value.
        (("items",), ("order__status_or_text",), (), (("delivered", 2), ("lost", 1), ("not shipped", 1), (None, 1))),
        (("revenue",), (), (f"{_STATUS} = 'lost'",), ((20,),)),
        # The comparison isn't true for the orders 4 and 5.
        (("revenue",), (), (f"{_STATUS} <> 'lost'",), ((50,),)),
        (("revenue",), (), (f"{_STATUS} IS NULL",), ((240,),)),
        # `EXISTS` is about all shipments, so this is about orders 1 and 2.
        (("revenue",), (), ("EXISTS(order__shipments WHERE status = 'lost')",), ((30,),)),
        (("revenue",), (), (f"EXISTS(order__shipments WHERE status = 'lost') AND {_STATUS} = 'delivered'",), ((10,),)),
        # A field with a lookup in an `EXISTS`, and in another lookup.
        (("revenue",), (), ("EXISTS(customer__orders WHERE latest_status = 'lost')",), ((30,),)),
        (("revenue",), ("customer__latest_order_status",), (), (("lost", 30), ("not shipped", 280))),
        (("delivered_share",), (), (), ((50 / 310,),)),
        # These are from the same shipment. Order 5 has the NULL of its latest shipment for both.
        (
            ("revenue",),
            ("order__latest_shipment", "order__latest_status", "order__latest_carrier", "order__latest_country"),
            (),
            (
                (11, "delivered", "slow", "FR", 10),
                (14, "lost", "fast", "US", 20),
                (16, "delivered", "slow", "FR", 40),
                (None, None, None, None, 80),
                (19, None, None, None, 160),
            ),
        ),
    ),
)
def test_queries(  # noqa: D103
    engine: EhatEngine,
    sql_client: SqlClient,
    metric_names: Sequence[str],
    group_by_names: Sequence[str],
    where: Sequence[str],
    expected_rows: Sequence[_Row],
) -> None:
    _check_rows(engine, sql_client, metric_names, where, expected_rows, group_by_names)


def test_orders_are_not_repeated(engine: EhatEngine, sql_client: SqlClient, schema: str) -> None:
    """A join with all shipments has a higher total, so the data of the other tests would show that mistake."""
    _check_rows(engine, sql_client, ("revenue",), (f"{_STATUS} IS NULL OR {_STATUS} <> ''",), ((310,),))
    (row,) = sql_client.query(
        f"SELECT SUM(amount) FROM {schema}.mb_orders LEFT JOIN {schema}.mb_shipments USING (order_id)"
    ).rows
    if row[0] != 540:
        pytest.fail(f"Expected a total of 540 for the join, got {row}")


def test_time_range(engine: EhatEngine, sql_client: SqlClient) -> None:
    """The latest shipment is from the whole table. Shipments 11, 12 and 18 are from January 5."""
    _check_rows(
        engine,
        sql_client,
        ("shipments",),
        (),
        ((11, 2), (19, 1)),
        ("order__latest_shipment",),
        last_day=datetime.datetime(2020, 1, 5),
    )


@pytest.mark.parametrize(
    "group_by_names, where",
    (
        # Each has the status in the group-by or the filter, as the two queries would be the same otherwise.
        (("metric_time__day", "order__$status"), ()),
        *(
            (group_by_names, where)
            for group_by_names in (("metric_time__day",), ("metric_time__day", "order__$status"))
            for where in (
                ("$status = 'delivered'",),
                ("$status IS NULL",),
                ("$status = 'lost' OR {{ TimeDimension('metric_time', 'day') }} = '2020-01-03'",),
            )
        ),
    ),
)
@pytest.mark.parametrize(
    "metric_names",
    (
        ("latest_revenue",),
        ("revenue_to_date",),
        ("revenue_last_2_days",),
        ("revenue_change",),
        ("daily_orders",),
        ("previous_daily_orders",),
        ("ship_rate",),
        ("revenue", "items"),
        ("daily_orders", "revenue_change"),
    ),
    ids="+".join,
)
def test_same_as_stored_value(
    engine: EhatEngine,
    sql_client: SqlClient,
    metric_names: Sequence[str],
    group_by_names: Sequence[str],
    where: Sequence[str],
) -> None:
    """The result has to be the same as with a column of the orders table that has the status of the latest shipment."""

    def create_request(dimension_name: str) -> EhatQueryRequest:
        return EhatQueryRequest.create(
            metric_names=metric_names,
            group_by_names=tuple(name.replace("$status", dimension_name) for name in group_by_names),
            where_constraints=(
                *(sql.replace("$status", f"{{{{ Dimension('order__{dimension_name}') }}}}") for sql in where),
                _UNTIL_DAY_4,
            ),
        )

    try:
        expected = engine.query(create_request("stored_status")).result_df
    except UnableToSatisfyQueryError:
        # A date and a field that isn't in the group-by can't be in one filter for a metric that fills missing dates.
        with pytest.raises(UnableToSatisfyQueryError):
            engine.explain(create_request("latest_status"))
        return
    if expected is None or len(expected.rows) == 0:
        pytest.fail("There are no rows to compare")
    request = create_request("latest_status")
    _check_rows(
        engine,
        sql_client,
        metric_names,
        request.where_constraints or (),
        expected.rows,
        request.group_by_names or (),
    )


@pytest.mark.parametrize("level", (SqlOptimizationLevel.O2, SqlOptimizationLevel.O5))
@pytest.mark.parametrize(
    "metric_name, dimension_names, shipments_count, carriers_count",
    (
        ("revenue", ("status",), 0, 0),
        ("items", ("status",), 0, 0),
        ("revenue", ("latest_status",), 1, 0),
        ("items", ("latest_status",), 1, 0),
        # The same row, so they share a join.
        ("revenue", ("latest_status", "latest_carrier", "status_or_text"), 1, 0),
        ("revenue", ("latest_country",), 1, 1),
        # Another order and another condition.
        ("revenue", ("latest_status", "first_shipment", "heavy_shipment"), 3, 0),
    ),
)
def test_shipments_are_only_read_for_queries_that_need_them(
    engine: EhatEngine,
    level: SqlOptimizationLevel,
    metric_name: str,
    dimension_names: Sequence[str],
    shipments_count: int,
    carriers_count: int,
) -> None:
    """Otherwise, each query for orders would read all the shipments."""
    sql = engine.explain(
        EhatQueryRequest.create(
            metric_names=(metric_name,),
            group_by_names=tuple(f"order__{name}" for name in dimension_names),
            sql_optimization_level=level,
        )
    ).sql_statement.sql
    counts = (sql.count(".mb_shipments"), sql.count(".mb_carriers"), sql.count("ROW_NUMBER"))
    if counts != (shipments_count, carriers_count, shipments_count):
        pytest.fail(f"Expected to read {shipments_count} and {carriers_count} tables in\n{sql}")


@pytest.mark.parametrize(
    "metric_names, group_by_names",
    ((("revenue", "items"), ("order__status",)), (("ship_rate",), ("metric_time__day",)), ((), ("order", "customer"))),
)
def test_other_queries(
    engine: EhatEngine, sql_client: SqlClient, schema: str, metric_names: Sequence[str], group_by_names: Sequence[str]
) -> None:
    """The SQL is the same as if no dimension had a lookup."""
    request = EhatQueryRequest.create(metric_names=metric_names, group_by_names=group_by_names)
    yaml_without_lookups = re.sub(r" filter: \"[^\"]*latest_status[^\"]*\"", "", _MANIFEST_YAML).replace(
        "$dimensions", ""
    )
    yaml_without_lookups = re.sub(r"lookups: \[.*\]", "expr: customer_id", yaml_without_lookups)
    if "lookups" in yaml_without_lookups:
        pytest.fail(f"There are still lookups in\n{yaml_without_lookups}")
    other_engine = _create_engine(yaml_without_lookups, sql_client, schema)
    sql, expected_sql = (x.explain(request).sql_statement.sql for x in (engine, other_engine))
    if sql != expected_sql:
        pytest.fail(f"Expected\n{expected_sql}\ngot\n{sql}")


_SHIPPED_AT = "{name: shipped_at, type: time, type_params: {time_granularity: day}}"


@pytest.mark.parametrize(
    "old, new, message",
    (
        (
            "latest_status, rows: order__shipments,",
            "latest_status, rows: order__shipment,",
            "Lookup `latest_status` of dimension `latest_status` in semantic model `orders` isn't valid. There is no "
            "`order__shipment`. `rows` can be used with `order__shipments`",
        ),
        (
            "latest_status, rows: order__shipments, field: status,",
            "latest_status, rows: order__shipments, field: state,",
            "In `field`: `state` isn't a field of `order__shipments`. The fields are: status, shipped_at, is_heavy, shipment, "
            "carrier, ",
        ),
        # A column that isn't a field.
        (
            "carrier, max_by: shipped_at",
            "carrier, max_by: weight",
            "`latest_carrier` ... In `max_by`: `weight` isn't a",
        ),
        (
            "shipment, min_by: shipped_at",
            "shipment, min_by: weight",
            "`first_shipment` ... In `min_by`: `weight` isn't",
        ),
        ("where: is_heavy", "where: weight > 5", "`heavy_shipment` ... In `where`: ... weight can't be used here"),
        ("where: is_heavy", "where: SUM(shipment) > 1", "can't have an aggregation"),
        ("where: is_heavy", "where: EXISTS(order__items)", "`where` can't have another EXISTS in the condition"),
        ("where: is_heavy", "where: ''", "`where` needs a condition"),
        ("where: is_heavy", "where: \"{{ Dimension('shipment__is_heavy') }}\"", "by their name, without braces"),
        ("carrier, max_by: shipped_at", "carrier, max_by: shipped_at DESC", "`shipped_at desc` isn't a field of"),
        (
            "rows: customer__orders, field: order,",
            "rows: order__customer__orders, field: order,",
            "has to start with an entity of semantic model",
        ),
        (
            _SHIPPED_AT,
            _SHIPPED_AT + "\n    - {name: region, type: categorical, is_partition: true}",
            "can't be used with `order__shipments`, as semantic model `shipments` has partitions.",
        ),
        (
            "- {name: country, type: categorical}",
            "- {name: country, type: categorical, is_partition: true}",
            "`latest_country` ... `carrier__country` isn't a field of `order__shipments`",
        ),
        (
            "{name: contact_number, type: unique, expr: contact_id}",
            "{name: contact_number, type: foreign, expr: contact_id}",
            "Lookup `main_contact` ... `contacts` has no primary or unique entity",
        ),
        (
            "customer__orders, field: order, max_by: ordered_at",
            "customer__orders, field: latest_order, max_by: ordered_at",
            "These dimensions use each other in their lookups: `orders.latest_order` -> `orders.latest_order`",
        ),
        (
            "customer__orders, field: order, max_by: ordered_at",
            "customer__orders, field: order, max_by: latest_order",
            "These dimensions use each other in their lookups: `orders.latest_order` -> `orders.latest_order`",
        ),
    ),
)
def test_invalid_definitions(sql_client: SqlClient, schema: str, old: str, new: str, message: str) -> None:
    """These are found when the engine is created, and not with the first query that uses the dimension."""
    if old not in _YAML:
        pytest.fail(f"{old} isn't in the manifest")
    with pytest.raises(SemanticManifestConfigurationError) as exception_info:
        _create_engine(_YAML.replace(old, new), sql_client, schema)
    parts = message.split(" ... ")
    if any(part not in str(exception_info.value) for part in parts):
        pytest.fail(f"Expected {parts} in {exception_info.value}")


def test_models_with_roles(engine_with_roles: EhatEngine, sql_client: SqlClient, schema: str) -> None:  # noqa: F811
    """User 1 invited users 2 and 3, and has two notes. User 2 bought from user 1, and user 3 from user 2."""
    first_dimension = "    - {name: balance_group,"
    for lookup, expected_values in (
        ("rows: user__invited_users, field: user, max_by: user", (3, None, None)),
        ("rows: user__invited_users, field: user, min_by: user", (2, None, None)),
        ("rows: inviter__notes, field: note, max_by: note", (None, 2, 2)),
        ("rows: user__purchases, field: item, max_by: sale", (None, "book", "lamp")),
        ("rows: user__purchases, field: seller__balance_group, max_by: sale", (None, "low", "low")),
    ):
        dimension = f"    - {{name: picked, type: categorical, lookups: [{{name: picked, {lookup}}}]}}\n"
        yaml = ROLES_YAML.replace(first_dimension, f"{dimension}{first_dimension}")
        expected_rows = tuple(zip((1, 2, 3), expected_values, (10, 20, 40), strict=True))
        engine = _create_engine(yaml, sql_client, schema)
        _check_rows(engine, sql_client, ("balance",), (), expected_rows, ("user", "user__picked"))


def test_queried_models(engine: EhatEngine) -> None:
    """The models that are read for the definition are included."""
    for dimension_name, expected_models in (
        ("latest_status", {"orders", "shipments"}),
        ("latest_country", {"orders", "shipments", "carriers"}),
        ("status", {"orders"}),
    ):
        models = engine._query_parser.parse_and_validate_query(
            metric_names=("revenue",), group_by_names=(f"order__{dimension_name}",)
        ).queried_semantic_models
        if {model.semantic_model_name for model in models} != expected_models:
            pytest.fail(f"Expected {expected_models}, got {models}")


_CLICKHOUSE_SETTING = ", single_join_prefer_left_table = 0"


def _render_sql(
    engine: EhatEngine,
    renderer: DefaultSqlPlanRenderer,
    level: SqlOptimizationLevel,
    metric_name: str,
    group_by_name: str,
) -> str:
    """The SQL is planned for the engine of the renderer, as the optimizers aren't the same for all."""
    sql_engine_type = renderer.EXPR_RENDERER.sql_engine
    if sql_engine_type is None:
        pytest.fail(f"{renderer} has no engine")
    dataflow_plan = engine.explain(
        EhatQueryRequest.create(metric_names=(metric_name,), group_by_names=(group_by_name,))
    ).dataflow_plan
    sql_plan = engine._to_sql_plan_converter.convert_to_sql_plan(
        sql_engine_type=sql_engine_type,
        optimization_level=level,
        dataflow_plan_node=dataflow_plan.sink_node,
    ).sql_plan
    return renderer.render_sql_plan(sql_plan).sql


@pytest.mark.parametrize(
    "renderer",
    (
        BigQuerySqlPlanRenderer(),
        ClickHouseSqlPlanRenderer(),
        DatabricksSqlPlanRenderer(),
        DuckDbSqlPlanRenderer(),
        PostgresSQLSqlPlanRenderer(),
        RedshiftSqlPlanRenderer(),
        SnowflakeSqlPlanRenderer(),
    ),
    ids=lambda renderer: renderer.__class__.__name__,
)
@pytest.mark.parametrize("level", (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5))
def test_rendered_sql(engine: EhatEngine, renderer: DefaultSqlPlanRenderer, level: SqlOptimizationLevel) -> None:
    """All engines get the order of NULLs without `NULLS LAST`, and quotes for SQL words. Only DuckDB can run here."""
    for dimension_name, pattern in (
        ("latest_status", r"([`\"])order\1 IS NOT NULL"),
        ("latest_status", r"([`\"])order\1 AS ehat__lookup_key"),
        ("main_contact", r"([`\"])type\1 = 'main'"),
    ):
        sql = _render_sql(engine, renderer, level, "revenue", f"order__{dimension_name}")
        order_pattern = (
            r"ORDER BY\s+CASE\s+WHEN \S*ehat__order IS NULL\s+THEN 1\s+ELSE 0\s+END ASC"
            r"\s*, \S*ehat__order DESC\s*, \S*ehat__key_0 DESC\s+\)"
        )
        if (_CLICKHOUSE_SETTING in sql) is not (renderer.EXPR_RENDERER.sql_engine is SqlEngine.CLICKHOUSE):
            pytest.fail(f"Expected the setting only for ClickHouse in\n{sql}")
        for expected_pattern in (r"ROW_NUMBER\(\) OVER \(", order_pattern, pattern):
            if re.search(expected_pattern, sql, re.IGNORECASE) is None:
                pytest.fail(f"Expected {expected_pattern} in\n{sql}")


def test_clickhouse_setting_is_only_for_lookups(engine: EhatEngine) -> None:
    """The SQL of a query without a lookup doesn't change, also if it has a join. At O0, unused lookups stay."""
    sql = _render_sql(engine, ClickHouseSqlPlanRenderer(), SqlOptimizationLevel.O5, "items", "order__status")
    if "JOIN" not in sql or _CLICKHOUSE_SETTING in sql:
        pytest.fail(f"Expected a join without the setting in\n{sql}")
