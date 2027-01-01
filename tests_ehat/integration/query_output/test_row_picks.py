"""Tests `pick_one`, which gives each order the fields of one of its shipments.

The main tables in `_TABLES`. The shipments of an order are in the order of their ID.

    order  customer  amount  ordered_at  shipments (ID, status, shipped_at)
    1      c1        10      2020-01-01  (11, lost, 01-05 09:00) (12, delivered, 01-05 17:00)
    2      c1        20      2020-01-02  (13, delivered, 01-06) (14, lost, 01-06)
    3      c2        40      2020-01-02  (15, pending, NULL) (16, delivered, 01-07)
    4      c2        80      2020-01-03

So the latest shipments are 12, 14 (the higher ID, as the time is the same) and 16 (the other one has no time).
"""

from __future__ import annotations

import datetime
import logging
import re
import textwrap
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Optional, Tuple

import pytest
from ehat_semantics.errors.error_classes import (
    InvalidQueryException,
    InvalidSemanticModelError,
    UnableToSatisfyQueryError,
)
from ehat_semantics.naming.linkable_spec_name import StructuredLinkableSpecName
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration

from ehat.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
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
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from ehat_semantic_interfaces.parsing.dir_to_model import parse_yaml_files_to_validation_ready_semantic_manifest
from ehat_semantic_interfaces.parsing.objects import YamlConfigFile
from ehat_semantic_interfaces.validations.semantic_manifest_validator import SemanticManifestValidator
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture
from tests_ehat.integration.query_output.test_exists_dimensions import fail_if_an_optimizer_fails  # noqa: F401

logger = logging.getLogger(__name__)

_Row = Tuple[object, ...]

# User 1 referred users 2 and 3, and user 2 referred user 4.
_TABLES: Mapping[str, str] = {
    "shipments": """(shipment_id, order_id, status, shipped_at, weight, carrier_id) AS (VALUES
        (11, 1, 'lost', TIMESTAMP '2020-01-05 09:00', 9, 'fast'),
        (12, 1, 'delivered', TIMESTAMP '2020-01-05 17:00', 1, 'slow'),
        (13, 2, 'delivered', TIMESTAMP '2020-01-06', 1, 'fast'),
        (14, 2, 'lost', TIMESTAMP '2020-01-06', 9, 'fast'),
        (15, 3, 'pending', NULL, 9, 'fast'),
        (16, 3, 'delivered', TIMESTAMP '2020-01-07', 1, 'slow'),
        (17, NULL, 'lost', TIMESTAMP '2020-01-08', 1, 'slow'))""",
    "orders": """(order_id, customer_id, status, amount, ordered_at) AS (VALUES
        (1, 'c1', 'open', 10, TIMESTAMP '2020-01-01'),
        (2, 'c1', 'open', 20, TIMESTAMP '2020-01-02'),
        (3, 'c2', 'closed', 40, TIMESTAMP '2020-01-02'),
        (4, 'c2', 'open', 80, TIMESTAMP '2020-01-03'))""",
    "items": """(item_id, order_id, added_at) AS (VALUES
        (1, 1, TIMESTAMP '2020-01-01'), (2, 1, TIMESTAMP '2020-01-01'), (3, 2, TIMESTAMP '2020-01-02'),
        (4, 4, TIMESTAMP '2020-01-03'), (5, NULL, TIMESTAMP '2020-01-03'))""",
    "carriers": "(carrier_id, country) AS (VALUES ('fast', 'US'), ('slow', 'FR'))",
    "scans": "(scan_id, shipment_id, scanned_at) AS (VALUES "
    "(1, 11, TIMESTAMP '2020-01-05'), (2, 12, TIMESTAMP '2020-01-05'), (3, 12, TIMESTAMP '2020-01-05'))",
    "contacts": """(contact_id, customer_id, contact_name, type, added_at) AS (VALUES
        (1, 'c1', 'Ann', 'main', TIMESTAMP '2019-01-01'), (2, 'c1', 'Bob', 'main', TIMESTAMP '2019-06-01'),
        (3, 'c1', 'Cat', 'other', TIMESTAMP '2019-12-01'), (4, 'c2', 'Dan', 'other', TIMESTAMP '2019-01-01'))""",
    "users": """(user_id, referrer_id, city, joined_at) AS (VALUES
        (1, NULL, 'Rome', TIMESTAMP '2020-01-01'), (2, 1, 'Oslo', TIMESTAMP '2020-01-02'),
        (3, 1, 'Lima', TIMESTAMP '2020-01-03'), (4, 2, 'Bonn', TIMESTAMP '2020-01-04'))""",
    "sales": """(sale_id, buyer_id, seller_id, price, sold_at) AS (VALUES
        (1, 1, 2, 10, TIMESTAMP '2020-01-01'), (2, 1, 3, 20, TIMESTAMP '2020-01-02'),
        (3, 2, 1, 40, TIMESTAMP '2020-01-03'), (4, 3, NULL, 80, TIMESTAMP '2020-01-03'))""",
}

_YAML = """
project_configuration:
  time_spines:
    - node_relation: {alias: mf_time_spine, schema_name: $schema}
      primary_column: {name: ds, time_granularity: day}
---
semantic_model:
  name: orders
  node_relation: {schema_name: $schema, alias: pick_orders}
  defaults: {agg_time_dimension: ordered_at}
  entities:
    - {name: order, type: primary, expr: order_id}
    - {name: customer, type: foreign, expr: customer_id, pick_one: [{name: latest, max_by: ordered_at}]}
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
    # The same as the field of the latest shipment, without using `pick_one`.
    - {name: stored_status, type: categorical}
---
semantic_model:
  name: shipments
  node_relation: {schema_name: $schema, alias: pick_shipments}
  defaults: {agg_time_dimension: shipped_at}
  entities:
    - {name: shipment, type: primary, expr: shipment_id}
    - name: order
      type: foreign
      expr: order_id
      pick_one:
        - {name: latest_shipment, max_by: shipped_at}
        - {name: first_shipment, min_by: shipped_at}
        - {name: latest, max_by: shipped_at, where: is_heavy}
    - {name: carrier, type: foreign, expr: carrier_id}
  measures:
    - {name: shipments, expr: "1", agg: sum, create_metric: true}
    - {name: deliveries, expr: "CASE WHEN status = 'delivered' THEN 1 END", agg: count, create_metric: true}
  dimensions:
    - {name: status, type: categorical}
    - {name: shipped_at, type: time, type_params: {time_granularity: day}}
    - {name: is_heavy, type: categorical, expr: weight > 5}
---
semantic_model:
  name: items
  node_relation: {schema_name: $schema, alias: pick_items}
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
  node_relation: {schema_name: $schema, alias: pick_carriers}
  entities: [{name: carrier, type: primary, expr: carrier_id}]
  dimensions: [{name: country, type: categorical}]
---
semantic_model:
  name: scans
  node_relation: {schema_name: $schema, alias: pick_scans}
  defaults: {agg_time_dimension: scanned_at}
  entities:
    - {name: scan, type: primary, expr: scan_id}
    - {name: shipment, type: foreign, expr: shipment_id}
  measures:
    - {name: scans, expr: "1", agg: sum, create_metric: true}
  dimensions:
    - {name: scanned_at, type: time, type_params: {time_granularity: day}}
---
semantic_model:
  name: contacts
  node_relation: {schema_name: $schema, alias: pick_contacts}
  primary_entity: contact
  entities:
    - {name: contact_number, type: unique, expr: contact_id}
    - name: customer
      type: foreign
      expr: customer_id
      pick_one: [{name: main_contact, where: "type = 'main' AND added_at < '2019-07-01'", max_by: added_at}]
  dimensions:
    - {name: contact_name, type: categorical}
    # A SQL word in some engines.
    - {name: type, type: categorical}
    - {name: added_at, type: time, type_params: {time_granularity: day}}
---
semantic_model:
  name: users
  node_relation: {schema_name: $schema, alias: pick_users}
  defaults: {agg_time_dimension: joined_at}
  entities:
    - {name: user, type: primary, expr: user_id}
    - name: user
      role: referrer
      type: foreign
      expr: referrer_id
      pick_one: [{name: latest_referral, max_by: joined_at}]
  measures:
    - {name: signups, expr: "1", agg: sum, create_metric: true}
  dimensions:
    - {name: city, type: categorical}
    - {name: joined_at, type: time, type_params: {time_granularity: day}}
---
semantic_model:
  name: sales
  node_relation: {schema_name: $schema, alias: pick_sales}
  defaults: {agg_time_dimension: sold_at}
  entities:
    - {name: sale, type: primary, expr: sale_id}
    - name: user
      role: buyer
      type: foreign
      expr: buyer_id
      related_name: purchases
      pick_one: [{name: latest_purchase, max_by: sold_at}]
    - name: user
      role: seller
      type: foreign
      expr: seller_id
      related_name: sales
      pick_one: [{name: latest_sale, max_by: sold_at}]
  measures:
    - {name: sales_amount, expr: price, agg: sum, create_metric: true}
  dimensions:
    - {name: sold_at, type: time, type_params: {time_granularity: day}}
---
metric:
  name: delivered_revenue
  type: simple
  type_params: {measure: revenue}
  filter: "{{ Dimension('order__latest_shipment__status') }} = 'delivered'"
---
metric:
  name: delivered_share
  type: ratio
  type_params:
    numerator:
      name: revenue
      alias: delivered
      filter: "{{ Dimension('order__latest_shipment__status') }} = 'delivered'"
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
---
metric:
  name: delivery_rate
  type: conversion
  type_params:
    conversion_type_params:
      base_measure: shipments
      conversion_measure: deliveries
      entity: shipment
      window: 7 days
      constant_properties: [{base_property: carrier, conversion_property: carrier}]
"""

_STATUS = "order__latest_shipment__status"
_STATUS_IN_FILTER = f"{{{{ Dimension('{_STATUS}') }}}}"
_UNTIL_DAY_4 = "{{ TimeDimension('metric_time', 'day') }} <= '2020-01-04'"


def _create_engine(yaml: str, sql_client: SqlClient, schema: str, has_picks: bool = True) -> EhatEngine:
    """Create an engine from the JSON for a valid manifest, as that's the format that dbt writes."""
    manifest = parse_yaml_files_to_validation_ready_semantic_manifest(
        [YamlConfigFile(filepath="orders.yaml", contents=textwrap.dedent(yaml).replace("$schema", schema))]
    ).semantic_manifest
    SemanticManifestValidator[PydanticSemanticManifest]().checked_validations(manifest)
    manifest = PydanticSemanticManifest.parse_raw(manifest.json())
    if not has_picks:
        manifest.metrics = [metric for metric in manifest.metrics if not metric.name.startswith("delivered_")]
        for semantic_model in manifest.semantic_models:
            for entity in semantic_model.entities:
                entity.pick_one = ()
    return EhatEngineTestFixture.from_parameters(sql_client, manifest).ehat_engine


@pytest.fixture(scope="module")
def schema(  # noqa: D103
    sql_client: SqlClient, create_source_tables: bool, ehat_test_configuration: EhatTestConfiguration
) -> str:
    schema = ehat_test_configuration.ehat_source_schema
    for name, rows in _TABLES.items():
        sql_client.execute(f"DROP TABLE IF EXISTS {schema}.pick_{name}")
        columns = "*"
        if name == "orders":
            columns += f""", (
                SELECT s.status FROM {schema}.pick_shipments s WHERE s.order_id = source_rows.order_id
                ORDER BY COALESCE(s.shipped_at, TIMESTAMP '1900-01-01') DESC, s.shipment_id DESC LIMIT 1
            ) AS stored_status"""
        sql_client.execute(
            f"CREATE TABLE {schema}.pick_{name} AS WITH source_rows {rows} SELECT {columns} FROM source_rows"
        )
    # Queries for PostgreSQL also run here, and this is the only function in them that DuckDB doesn't have.
    if sql_client.sql_engine_type is SqlEngine.DUCKDB:
        sql_client.execute("CREATE OR REPLACE MACRO make_interval(days := 0) AS to_days(CAST(days AS INTEGER))")
    return schema


@pytest.fixture(scope="module")
def engine(sql_client: SqlClient, schema: str) -> EhatEngine:
    """An engine for the semantic models above."""
    return _create_engine(_YAML, sql_client, schema)


def _sorted_rows(rows: Sequence[_Row]) -> Sequence[_Row]:
    """Sort the rows and use the same type for all numbers. Numbers from different aggregations differ in type."""
    return sorted(
        (
            tuple(round(float(str(value)), 6) if type(value) in (int, float, Decimal) else value for value in row)
            for row in rows
        ),
        key=str,
    )


def _query(
    engine: EhatEngine,
    sql_client: SqlClient,
    metric_names: Sequence[str],
    group_by_names: Sequence[str] = (),
    where: Sequence[str] = (),
    time_range: Tuple[Optional[datetime.datetime], Optional[datetime.datetime]] = (None, None),
) -> Sequence[_Row]:
    """Return the rows, which have to be the same with and without optimizers, and for the SQL of another engine."""
    first_rows: Optional[Sequence[_Row]] = None
    for level, optimizations in (
        (SqlOptimizationLevel.O0, frozenset[DataflowPlanOptimization]()),
        (SqlOptimizationLevel.O5, frozenset((DataflowPlanOptimization.SOURCE_SCAN,))),
        (SqlOptimizationLevel.O5, DataflowPlanOptimization.all_optimizations()),
    ):
        result = engine.explain(
            EhatQueryRequest.create(
                metric_names=metric_names,
                group_by_names=group_by_names,
                where_constraints=where,
                time_constraint_start=time_range[0],
                time_constraint_end=time_range[1],
                sql_optimization_level=level,
                dataflow_plan_optimizations=optimizations,
            )
        )
        sql_plan = result.convert_to_sql_plan_result.sql_plan
        for sql in (result.sql_statement.sql, PostgresSQLSqlPlanRenderer().render_sql_plan(sql_plan).sql):
            rows = _sorted_rows(sql_client.query(sql).rows)
            if first_rows is None:
                first_rows = rows
            if rows != first_rows:
                pytest.fail(f"With {level} and {optimizations}, expected {first_rows}, got {rows} from\n{sql}")
    if first_rows is None:
        pytest.fail("No query was run")
    return first_rows


def _check_rows(actual_rows: Sequence[_Row], expected_rows: Sequence[_Row]) -> None:
    if _sorted_rows(actual_rows) != _sorted_rows(expected_rows):
        pytest.fail(f"Expected {expected_rows}, got {actual_rows}")


@pytest.mark.parametrize(
    "metric_names, group_by_names, where, expected_rows",
    (
        (("revenue",), (_STATUS,), (), (("delivered", 50), ("lost", 20), (None, 80))),
        # The shipments of an order with the given latest status. The last one is the shipment without an order.
        (
            ("revenue", "shipments"),
            (_STATUS,),
            (),
            (("delivered", 50, 4), ("lost", 20, 2), (None, 80, 1)),
        ),
        (("average_amount", "buyers"), (_STATUS,), (), (("delivered", 25, 2), ("lost", 20, 1), (None, 80, 1))),
        (("items",), (_STATUS,), (), (("delivered", 2), ("lost", 1), (None, 2))),
        (("revenue",), (), (f"{_STATUS_IN_FILTER} = 'lost'",), ((20,),)),
        # Order 4 has no shipments, so the comparison isn't true.
        (("revenue",), (), (f"{_STATUS_IN_FILTER} <> 'lost'",), ((50,),)),
        (("revenue",), (), (f"{_STATUS_IN_FILTER} <> 'lost' OR {_STATUS_IN_FILTER} IS NULL",), ((130,),)),
        (("revenue",), (), (f"{_STATUS_IN_FILTER} IS NULL",), ((80,),)),
        # `EXISTS` is about all shipments, so this is about orders 1 and 2.
        (("revenue",), (), ("EXISTS(order__shipments WHERE status = 'lost')",), ((30,),)),
        (
            ("revenue",),
            (),
            (f"EXISTS(order__shipments WHERE status = 'lost') AND {_STATUS_IN_FILTER} = 'delivered'",),
            ((10,),),
        ),
        (("delivered_revenue", "delivered_share"), (), (), ((50, 1 / 3),)),
        (("revenue",), ("order__latest_shipment__carrier",), (), (("slow", 50), ("fast", 20), (None, 80))),
        (("revenue",), (), ("{{ Dimension('latest_shipment__is_heavy', entity_path=['order']) }}",), ((20,),)),
        (
            ("revenue",),
            ("order__latest_shipment__shipped_at__month",),
            (),
            ((datetime.datetime(2020, 1, 1), 70), (None, 80)),
        ),
        (
            ("revenue",),
            (),
            ("{{ TimeDimension('order__latest_shipment__shipped_at', 'day') }} >= '2020-01-06'",),
            ((60,),),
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
    _check_rows(_query(engine, sql_client, metric_names, group_by_names, where), expected_rows)


def test_orders_are_not_repeated(engine: EhatEngine, sql_client: SqlClient, schema: str) -> None:
    """A join with all shipments has a higher total, so the data of the other tests would show that mistake."""
    _check_rows(_query(engine, sql_client, ("revenue",)), ((150,),))
    _check_rows(
        sql_client.query(
            f"SELECT SUM(amount) FROM {schema}.pick_orders LEFT JOIN {schema}.pick_shipments USING (order_id)"
        ).rows,
        ((220,),),
    )


@pytest.mark.parametrize(
    "pick_name, expected_rows",
    (
        # See the description of this file.
        ("latest_shipment", ((1, 12), (2, 14), (3, 16), (4, None))),
        # With `min_by`, the lower ID is used for the same time, and no time is still the last choice.
        ("first_shipment", ((1, 11), (2, 13), (3, 16), (4, None))),
        # Only heavy shipments. The one of order 3 has no time, but it's the only one.
        ("latest", ((1, 11), (2, 14), (3, 15), (4, None))),
    ),
)
def test_picked_row(engine: EhatEngine, sql_client: SqlClient, pick_name: str, expected_rows: Sequence[_Row]) -> None:
    """Without a metric, this has all orders. Shipment 17 has no order, so it isn't in the result."""
    _check_rows(_query(engine, sql_client, (), ("order", f"order__{pick_name}__shipment")), expected_rows)


def test_condition(engine: EhatEngine, sql_client: SqlClient) -> None:
    """Cat was added last, but isn't a main contact. Customer c2 has no main contact."""
    _check_rows(
        _query(engine, sql_client, ("revenue",), ("customer", "customer__main_contact__contact_name")),
        (("c1", "Bob", 30), ("c2", None, 120)),
    )


def test_several_picks(engine: EhatEngine, sql_client: SqlClient) -> None:
    """Different picks can be in one query, also if they have the same name for different entities."""
    _check_rows(
        _query(
            engine,
            sql_client,
            ("revenue",),
            ("order", "order__latest__status", "customer__latest__status", "order__first_shipment__status"),
            (
                "{{ Dimension('customer__main_contact__contact_name') }} = 'Bob' OR {{ Dimension('order__status') }} = 'open'",
            ),
        ),
        ((1, "lost", "open", "lost", 10), (2, "lost", "open", "delivered", 20), (4, None, "open", None, 80)),
    )


@pytest.mark.parametrize(
    "metric_name, group_by_names, expected_rows",
    (
        # User 1 bought sale 2 last, and sold sale 3.
        ("sales_amount", ("sale", "buyer__latest_purchase__sale"), ((1, 2, 10), (2, 2, 20), (3, 3, 40), (4, 4, 80))),
        (
            "sales_amount",
            ("sale", "seller__latest_purchase__sale"),
            ((1, 3, 10), (2, 4, 20), (3, 2, 40), (4, None, 80)),
        ),
        ("sales_amount", ("sale", "buyer__latest_sale__sale"), ((1, 3, 10), (2, 3, 20), (3, 1, 40), (4, 2, 80))),
        # The table of users links to itself.
        (
            "signups",
            ("user", "user__latest_referral__city"),
            ((1, "Lima", 1), (2, "Bonn", 1), (3, None, 1), (4, None, 1)),
        ),
        (
            "signups",
            ("user", "referrer__latest_referral__city"),
            ((1, None, 1), (2, "Lima", 1), (3, "Lima", 1), (4, "Bonn", 1)),
        ),
        (
            "sales_amount",
            ("sale", "buyer__latest_referral__city"),
            ((1, "Lima", 10), (2, "Lima", 20), (3, "Bonn", 40), (4, None, 80)),
        ),
    ),
)
def test_roles(
    engine: EhatEngine,
    sql_client: SqlClient,
    metric_name: str,
    group_by_names: Sequence[str],
    expected_rows: Sequence[_Row],
) -> None:
    """A pick on an entity with a role belongs to the joined entity, so it's there for all of its roles."""
    _check_rows(_query(engine, sql_client, (metric_name,), group_by_names), expected_rows)


@pytest.mark.parametrize(
    "where",
    (
        (),
        ("$status = 'delivered'",),
        ("$status IS NULL",),
        ("$status = 'lost' OR {{ TimeDimension('metric_time', 'day') }} = '2020-01-03'",),
        (
            "$status = 'lost' OR {{ Dimension('order__status') }} = 'closed' "
            "OR {{ TimeDimension('metric_time', 'day') }} = '2020-01-03'",
        ),
    ),
    ids=("no_filter", "delivered", "no_shipment", "lost_or_day_3", "lost_or_closed_or_day_3"),
)
@pytest.mark.parametrize(
    "group_by_names", (("metric_time__day",), ("metric_time__day", "$status"), ("metric_time__day", "order"))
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
    ids=lambda metric_names: "+".join(metric_names),
)
def test_same_as_stored_value(
    engine: EhatEngine,
    sql_client: SqlClient,
    metric_names: Sequence[str],
    group_by_names: Sequence[str],
    where: Sequence[str],
) -> None:
    """The result has to be the same as with a column of the orders table that has the status of the latest shipment."""

    def run(status_name: str) -> Sequence[_Row]:
        status_in_filter = f"{{{{ Dimension('{status_name}') }}}}"
        try:
            return _query(
                engine,
                sql_client,
                metric_names,
                tuple(name.replace("$status", status_name) for name in group_by_names),
                (*(sql.replace("$status", status_in_filter) for sql in where), _UNTIL_DAY_4),
            )
        except UnableToSatisfyQueryError:
            # Some filters with a date in an `OR` can't be used with filled dates. That also has to be the same.
            return (("not supported",),)

    expected_rows = run("order__stored_status")
    if len(expected_rows) == 0:
        pytest.fail("There are no rows to compare")
    _check_rows(run(_STATUS), expected_rows)


@pytest.mark.parametrize(
    "metric_names, group_by_names, where, expected_rows",
    (
        ((), (_STATUS,), (), (("delivered",), ("lost",))),
        (
            (),
            (_STATUS, "order__first_shipment__status"),
            (),
            (("delivered", "lost"), ("lost", "delivered"), ("delivered", "delivered")),
        ),
        # Order 4 has no shipments. Order 3 isn't in `items`, which also has the ID of the order.
        ((), ("order", _STATUS), (), ((1, "delivered"), (2, "lost"), (3, "delivered"), (4, None))),
        ((), ("order",), (f"{_STATUS_IN_FILTER} IS NULL",), ((4,),)),
        (
            (),
            ("order", "order__status", _STATUS),
            (),
            ((1, "open", "delivered"), (2, "open", "lost"), (3, "closed", "delivered"), (4, "open", None)),
        ),
        (
            (),
            ("user", "user__city", "user__latest_referral__city"),
            (),
            ((1, "Rome", "Lima"), (2, "Oslo", "Bonn"), (3, "Lima", None), (4, "Bonn", None)),
        ),
        # Customer c2 has no main contact.
        (
            (),
            ("customer", "customer__main_contact__contact_name", "customer__latest__status"),
            (),
            (("c1", "Bob", "open"), ("c2", None, "open")),
        ),
        # User 3 didn't refer anyone, but is still a user.
        (
            ("sales_amount",),
            ("buyer__user", "buyer__latest_referral__city"),
            (),
            ((1, "Lima", 30), (2, "Bonn", 40), (3, None, 80)),
        ),
    ),
)
def test_entities_without_picked_row(
    engine: EhatEngine,
    sql_client: SqlClient,
    metric_names: Sequence[str],
    group_by_names: Sequence[str],
    where: Sequence[str],
    expected_rows: Sequence[_Row],
) -> None:
    """The ID of an entity comes from a table that has all of them, unless all fields are from the picked rows."""
    _check_rows(_query(engine, sql_client, metric_names, group_by_names, where), expected_rows)


def test_time_range(engine: EhatEngine, sql_client: SqlClient) -> None:
    """The latest shipment is the latest one of all, and not the one in the time range."""
    day_5 = datetime.datetime(2020, 1, 5)
    _check_rows(_query(engine, sql_client, ("shipments",), (_STATUS,), (), (day_5, day_5)), (("delivered", 2),))
    day_6 = datetime.datetime(2020, 1, 6)
    _check_rows(_query(engine, sql_client, ("shipments",), (_STATUS,), (), (day_6, day_6)), (("lost", 2),))


@pytest.mark.parametrize(
    "metric_names, group_by_names",
    (
        (("scans",), ("shipment__status",)),
        # Both joins have to go through all shipments.
        (("scans",), ("shipment__carrier__country",)),
        (("scans",), ("shipment__order",)),
        (("shipments",), ("shipment", "carrier", "carrier__country")),
        (("items",), ("order__customer",)),
        # A constant property is an entity here, which is a normal field of the picked rows.
        (("delivery_rate",), ("metric_time__day",)),
        (("signups",), ("referrer__city",)),
        # Not every user has a picked row, so these have to come from `users`.
        (("signups",), ("referrer__user",)),
        (("sales_amount",), ("buyer__user",)),
        (("sales_amount",), ("buyer__referrer__city",)),
        ((), ("user",)),
        ((), ("customer",)),
    ),
)
def test_queries_without_picked_rows(
    engine: EhatEngine, sql_client: SqlClient, schema: str, metric_names: Sequence[str], group_by_names: Sequence[str]
) -> None:
    """The SQL of other queries is the same as if the manifest didn't have `pick_one`."""
    request = EhatQueryRequest.create(metric_names=metric_names, group_by_names=group_by_names)
    sql, sql_without_picks = (
        current_engine.explain(request).sql_statement.sql
        for current_engine in (engine, _create_engine(_YAML, sql_client, schema, has_picks=False))
    )
    if sql != sql_without_picks:
        pytest.fail(f"Expected\n{sql_without_picks}\ngot\n{sql}")
    if len(sql_client.query(sql).rows) == 0:
        pytest.fail(f"There are no rows from\n{sql}")


@pytest.mark.parametrize(
    "group_by_names, where, message",
    (
        (
            ("order__latest_shipment",),
            (),
            "`order__latest_shipment` is a row. Use one of its fields: `order__latest_shipment__status`, ",
        ),
        ((), ("{{ Dimension('order__latest_shipment') }} = 1",), "`order__latest_shipment` is a row. "),
        ((), ("{{ Entity('order__latest_shipment') }} = 1",), "`order__latest_shipment` is a row. "),
        (
            (),
            ("EXISTS(order__latest_shipment WHERE status = 'lost')",),
            "`order__latest_shipment` is one row, so its fields can be used in a query without EXISTS, such as "
            "{{ Dimension('order__latest_shipment__status') }}",
        ),
        (
            ("order__shipments__carrier",),
            (),
            "Or use the value of one row: `order__latest_shipment__carrier`, `order__first_shipment__carrier`, "
            "`order__latest__carrier`",
        ),
        # Nothing is joined through the picked row.
        (("order__latest_shipment__carrier__country",), (), "does not match any of the available group-by-items"),
    ),
)
def test_invalid_queries(engine: EhatEngine, group_by_names: Sequence[str], where: Sequence[str], message: str) -> None:
    """The errors say what to write instead."""
    with pytest.raises(InvalidQueryException) as exception_info:
        engine.explain(
            EhatQueryRequest.create(metric_names=("revenue",), group_by_names=group_by_names, where_constraints=where)
        )
    if message not in re.sub(r"\s+", " ", str(exception_info.value)):
        pytest.fail(f"Expected {message!r} in {exception_info.value}")


@pytest.mark.parametrize(
    "condition, message",
    (
        ("wieght > 5", "In `where: wieght > 5` of `latest` in semantic model `shipments`: wieght can't be used here."),
        # A column that isn't a field.
        ("weight > 5", "weight can't be used here.\nThe fields are: status, shipped_at, is_heavy, shipment, carrier."),
        ("SUM(shipment) > 1", "it can't have an aggregation"),
        ("shipment IN (SELECT 1)", "can't have a SELECT"),
    ),
)
def test_invalid_condition(sql_client: SqlClient, schema: str, condition: str, message: str) -> None:
    """The fields in the condition are checked before there is a query."""
    with pytest.raises(InvalidSemanticModelError, match=re.escape(message)):
        _create_engine(_YAML.replace("where: is_heavy", f"where: {condition}"), sql_client, schema)


def test_suggested_picks(engine: EhatEngine) -> None:
    """An error about a field of many rows only suggests picks of the same entity that have the field."""
    for group_by_name, expected_use, expected_picks in (
        # `EACH` can't group by a date.
        ("user__purchases__sold_at", "EXISTS(user__purchases WHERE", ["`user__latest_purchase__sold_at`"]),
        ("user__sales__sold_at", "EXISTS(user__sales WHERE", ["`user__latest_sale__sold_at`"]),
        ("user__sales__sale", "EACH(user__sales.sale)", ["`user__latest_sale__sale`"]),
        ("user__users__user", "EACH(user__users.user)", []),
    ):
        with pytest.raises(InvalidQueryException) as exception_info:
            engine.explain(EhatQueryRequest.create(metric_names=("signups",), group_by_names=(group_by_name,)))
        message = str(exception_info.value)
        if expected_use not in message or re.findall(r"`user__latest_\w+`", message) != expected_picks:
            pytest.fail(f"Expected {expected_picks} in\n{message}")


def test_lists(engine: EhatEngine, sql_client: SqlClient, schema: str) -> None:
    """The fields of picked rows are listed with the name to use in queries, and with the model in the manifest."""
    expected_names = {
        f"order__{pick_name}__{field_name}"
        for pick_name in ("latest_shipment", "first_shipment", "latest")
        for field_name in ("status", "shipped_at", "is_heavy", "shipment", "carrier")
    }
    for metric_names in (None, ["revenue"]):
        name_to_model = {
            dimension.granularity_free_dunder_name: dimension.semantic_model_reference
            for dimension in engine.list_dimensions(metric_names)
            if len(dimension.entity_links) == 2 and dimension.entity_links[0].element_name == "order"
        }
        if set(name_to_model) != expected_names:
            pytest.fail(f"Expected {expected_names}, got {set(name_to_model)}")
        if {model and model.semantic_model_name for model in name_to_model.values()} != {"shipments"}:
            pytest.fail(f"Unexpected models: {name_to_model}")

    # All names in the list can be used.
    names = [dimension.granularity_free_dunder_name for dimension in engine.list_dimensions(["signups"])]
    if "user__latest_referral__city" not in names:
        pytest.fail(f"Expected the city of the latest referral in {names}")
    for name in names:
        engine.explain(EhatQueryRequest.create(metric_names=("signups",), group_by_names=(name,)))
    # It doesn't have the ID of the referred user, as `user__latest_referral__user` has the same name twice.
    referral_names = {name for name in names if "latest_referral" in name}
    if any(name.endswith("__user") for name in referral_names):
        pytest.fail(f"Unexpected fields: {referral_names}")

    engine_without_picks = _create_engine(_YAML, sql_client, schema, has_picks=False)
    if engine.entities_for_metrics(["signups"]) != engine_without_picks.entities_for_metrics(["signups"]):
        pytest.fail(f"Unexpected entities: {engine.entities_for_metrics(['signups'])}")

    # There are still many shipments for an order.
    collection_names = {collection.dunder_name for collection in engine.list_collections(["revenue"])}
    if "order__shipments" not in collection_names or any("latest" in name for name in collection_names):
        pytest.fail(f"Unexpected collections: {collection_names}")


def test_group_by_exists(engine: EhatEngine) -> None:  # noqa: D103
    for entity_links, element_name, expected_result in (
        (("order", "latest_shipment"), "status", True),
        (("buyer", "latest_sale"), "sold_at", True),
        (("order", "latest_sale"), "sold_at", False),
        (("latest_shipment",), "status", False),
        (("order", "latest_shipment"), "amount", False),
        (("order",), "status", True),
    ):
        name = StructuredLinkableSpecName(entity_link_names=entity_links, element_name=element_name)
        if engine.group_by_exists(name) != expected_result:
            pytest.fail(f"Expected {expected_result} for {name}")


def test_queried_models(engine: EhatEngine) -> None:
    """Callers get the model in the manifest, as they don't know the one for the picked rows."""
    for group_by_names, where in (((_STATUS,), ()), ((), (f"{_STATUS_IN_FILTER} = 'lost'",))):
        models = engine._query_parser.parse_and_validate_query(
            metric_names=("revenue",), group_by_names=group_by_names, where_constraint_strs=where
        ).queried_semantic_models
        if [model.semantic_model_name for model in models] != ["orders", "shipments"]:
            pytest.fail(f"Unexpected models: {models}")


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
    """All engines get the order of NULLs without `NULLS LAST`, and quotes for SQL words. Only DuckDB can run here.

    BigQuery doesn't document `NULLS LAST` for window functions, and the default differs between engines.
    """
    for group_by_name, patterns in (
        (_STATUS, (r"([`\"])order\1 IS NOT NULL",)),
        ("customer__main_contact__contact_name", (r"([`\"])type\1 = 'main'",)),
    ):
        sql_plan = engine.explain(
            EhatQueryRequest.create(
                metric_names=("revenue",), group_by_names=(group_by_name,), sql_optimization_level=level
            )
        ).convert_to_sql_plan_result.sql_plan
        sql = renderer.render_sql_plan(sql_plan).sql
        for pattern in (
            r"ROW_NUMBER\(\) OVER \(",
            r"WHEN \S*ehat_order_0 IS NULL\s+THEN 1\s+ELSE 0\s+END\s+, \S*ehat_order_0 DESC\s+, \S*ehat_order_1 DESC\s+\)",
            *patterns,
        ):
            if re.search(pattern, sql, re.IGNORECASE) is None:
                pytest.fail(f"Expected {pattern} in\n{sql}")
