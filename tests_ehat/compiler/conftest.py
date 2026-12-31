"""A small manifest with all types of metrics, and a DuckDB database with its tables."""

from __future__ import annotations

import logging
from collections.abc import Iterator

import duckdb
import pytest

from ehat import EhatCompiler
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from ehat_semantic_interfaces.parsing.dir_to_model import parse_yaml_files_to_validation_ready_semantic_manifest
from ehat_semantic_interfaces.parsing.objects import YamlConfigFile

logger = logging.getLogger(__name__)

_MANIFEST_YAML = """\
project_configuration:
  time_spines:
    - node_relation: {schema_name: shop, alias: days}
      primary_column: {name: ds, time_granularity: day}
---
semantic_model:
  name: orders
  node_relation: {schema_name: shop, alias: orders}
  no_default_path_to: [region]
  defaults: {agg_time_dimension: ordered_at}
  entities:
    - {name: order, type: primary, expr: order_id}
    - {name: user, role: buyer, type: foreign, expr: buyer_id}
    - {name: user, role: seller, type: foreign, expr: seller_id}
  dimensions:
    - {name: ordered_at, type: time, type_params: {time_granularity: day}}
    - {name: channel, type: categorical}
---
semantic_model:
  name: users
  node_relation: {schema_name: shop, alias: users}
  entities:
    - {name: user, type: primary, expr: user_id}
    - {name: region, type: foreign, expr: region_id}
  dimensions:
    - {name: country, type: categorical}
    - {name: joined_at, type: time, type_params: {time_granularity: month}}
---
semantic_model:
  name: regions
  node_relation: {schema_name: shop, alias: regions}
  entities: [{name: region, type: primary, expr: region_id}]
  dimensions: [{name: region_name, type: categorical}]
---
semantic_model:
  name: visits
  node_relation: {schema_name: shop, alias: visits}
  defaults: {agg_time_dimension: visited_at}
  entities:
    - {name: visit, type: primary, expr: visit_id}
    - {name: user, type: foreign, expr: user_id}
  dimensions: [{name: visited_at, type: time, type_params: {time_granularity: day}}]
---
semantic_model:
  name: signups
  node_relation: {schema_name: shop, alias: signups}
  defaults: {agg_time_dimension: signed_up_at}
  entities:
    - {name: signup, type: primary, expr: signup_id}
    - {name: user, type: foreign, expr: user_id}
  dimensions: [{name: signed_up_at, type: time, type_params: {time_granularity: day}}]
"""

# Name -> settings of a simple metric.
_SIMPLE_METRICS = {
    "order_count": "expr: order_id, metric_aggregation_params: {semantic_model: orders, agg: count}",
    "buyers": "expr: buyer_id, metric_aggregation_params: {semantic_model: orders, agg: count_distinct}",
    "revenue": "expr: amount, metric_aggregation_params: {semantic_model: orders, agg: sum}",
    "average_amount": "expr: amount, metric_aggregation_params: {semantic_model: orders, agg: average}",
    "smallest_amount": "expr: amount, metric_aggregation_params: {semantic_model: orders, agg: min}",
    "largest_amount": "expr: amount, metric_aggregation_params: {semantic_model: orders, agg: max}",
    "median_amount": "expr: amount, metric_aggregation_params: {semantic_model: orders, agg: median}",
    "visits": "expr: visit_id, metric_aggregation_params: {semantic_model: visits, agg: count}",
    "signups": "expr: signup_id, metric_aggregation_params: {semantic_model: signups, agg: count}",
}

_OTHER_METRICS_YAML = """\
metric:
  name: cost
  type: simple
  type_params: {is_private: true, expr: cost, metric_aggregation_params: {semantic_model: orders, agg: sum}}
---
metric:
  name: revenue_or_0
  type: simple
  type_params:
    expr: amount
    metric_aggregation_params: {semantic_model: orders, agg: sum}
    fill_nulls_with: 0
    join_to_timespine: true
---
metric:
  name: revenue_or_7
  type: simple
  type_params:
    expr: amount
    metric_aggregation_params: {semantic_model: orders, agg: sum}
    fill_nulls_with: 7
---
metric:
  name: us_revenue
  type: simple
  type_params: {expr: amount, metric_aggregation_params: {semantic_model: orders, agg: sum}}
  filter: "{{ Dimension('buyer__country') }} = 'US' AND {{ TimeDimension('metric_time', 'month') }} >= '2024-01-01'"
---
metric:
  name: margin
  type: derived
  type_params: {expr: revenue - cost, metrics: [{name: revenue}, {name: cost}]}
---
metric:
  name: cost_share
  type: ratio
  type_params: {numerator: {name: cost}, denominator: {name: revenue}}
---
metric:
  name: revenue_growth
  type: derived
  type_params:
    expr: revenue - revenue_last_week
    metrics: [{name: revenue}, {name: revenue, offset_window: 7 days, alias: revenue_last_week}]
---
metric:
  name: visitor_events
  type: derived
  type_params:
    expr: visits + signups
    metrics:
      - {name: visits, filter: "{{ Metric('visits', group_by=['user']) }} > 0"}
      - {name: signups, filter: "{{ Metric('visits', group_by=['user']) }} > 0"}
---
metric:
  name: revenue_last_3_days
  type: cumulative
  type_params: {cumulative_type_params: {metric: {name: revenue}, window: 3 days}}
---
metric:
  name: revenue_month_to_date
  type: cumulative
  type_params: {cumulative_type_params: {metric: {name: revenue}, grain_to_date: month}}
---
metric:
  name: all_time_buyers
  type: cumulative
  type_params: {cumulative_type_params: {metric: {name: buyers}}}
---
metric:
  name: all_time_revenue_or_7
  type: cumulative
  type_params: {cumulative_type_params: {metric: {name: revenue_or_7}}}
---
metric:
  name: all_time_revenue_or_3
  type: cumulative
  type_params: {fill_nulls_with: 3, cumulative_type_params: {metric: {name: revenue}}}
---
metric:
  name: signup_rate
  type: conversion
  type_params:
    conversion_type_params: {entity: user, window: 5 days, base_metric: {name: visits}, conversion_metric: {name: signups}}
---
saved_query:
  name: big_sellers
  description: Orders on the web of sellers, by the total revenue of each
  query_params:
    metrics: [revenue, order_count]
    group_by:
      - TimeDimension('metric_time', 'week')
      - Entity('seller')
      - Dimension('region__region_name', entity_path=['buyer'])
      - Metric('revenue', group_by=['seller'])
    where: ["{{ Dimension('order__channel') }} = 'web'"]
    order_by: [Metric('revenue').descending(True), Entity('seller')]
    limit: 5
  exports:
    - {name: big_sellers_table, config: {export_as: table, schema: marts, alias: sellers}}
"""

# Saved queries that have the same name as the metric, by day.
_DAILY_METRICS = ("revenue", "margin", "revenue_growth", "revenue_last_3_days", "revenue_month_to_date", "signup_rate")


def _manifest_yaml() -> str:
    documents = [_MANIFEST_YAML, _OTHER_METRICS_YAML]
    for name, settings in _SIMPLE_METRICS.items():
        documents.append(f"metric:\n  name: {name}\n  type: simple\n  type_params: {{{settings}}}\n")
    for name in _DAILY_METRICS:
        documents.append(
            f"saved_query:\n  name: daily_{name}\n"
            f"  query_params: {{metrics: [{name}], group_by: [\"TimeDimension('metric_time', 'day')\"]}}\n"
        )
    return "---\n".join(documents)


@pytest.fixture(scope="session")
def shop_manifest() -> PydanticSemanticManifest:
    """The manifest as parsed from YAML."""
    result = parse_yaml_files_to_validation_ready_semantic_manifest(
        [YamlConfigFile(filepath="shop.yaml", contents=_manifest_yaml())], apply_transformations=False
    )
    return result.semantic_manifest


@pytest.fixture(scope="session")
def shop_compiler(shop_manifest: PydanticSemanticManifest) -> EhatCompiler:
    """Compiles queries to SQL for `shop_database`."""
    return EhatCompiler.from_manifest_json(shop_manifest.json(), "duckdb")


@pytest.fixture
def shop_database() -> Iterator[duckdb.DuckDBPyConnection]:
    """One order, visit and signup for each day from January through March 2024."""
    with duckdb.connect() as connection:
        connection.execute(
            """
            CREATE SCHEMA shop;
            CREATE TABLE shop.days AS
                SELECT ds FROM range(TIMESTAMP '2023-12-01', TIMESTAMP '2024-06-01', INTERVAL 1 DAY) AS days(ds);
            CREATE TABLE shop.orders AS
                SELECT
                    i AS order_id, TIMESTAMP '2024-01-01' + INTERVAL (i) DAY AS ordered_at, i % 3 AS buyer_id,
                    i % 2 AS seller_id, 10 + i AS amount, i % 5 AS cost, if(i % 4 = 0, 'store', 'web') AS channel
                FROM range(91) AS orders(i);
            CREATE TABLE shop.visits AS
                SELECT order_id AS visit_id, order_id AS user_id, ordered_at AS visited_at FROM shop.orders;
            CREATE TABLE shop.signups AS
                SELECT order_id AS signup_id, order_id AS user_id, ordered_at + INTERVAL 2 DAY AS signed_up_at
                FROM shop.orders;
            CREATE TABLE shop.users AS
                SELECT i AS user_id, i % 2 AS region_id, ['US', 'CA'][i % 2 + 1] AS country,
                    TIMESTAMP '2023-01-01' AS joined_at
                FROM range(91) AS users(i);
            CREATE TABLE shop.regions AS SELECT i AS region_id, 'region ' || i AS region_name FROM range(2) AS regions(i);
            """
        )
        yield connection
