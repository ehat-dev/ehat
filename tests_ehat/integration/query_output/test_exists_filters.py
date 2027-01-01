"""Tests `EXISTS(order__tags WHERE ...)` in filters, for models with many rows for each row of the metric.

The tables in `_TABLES_SQL`. `gift` is on order 1 three times and on order 2 once. Order 4 has no tags, and the tag of
order 5 has no name. Labels give the tag names a group: `gift` and `sale` are `promo`, and `sale` is also old.

    order  customer  status  amount  ordered_at  tags (name, weight, tagged_at)
    1      c1        open    10      2020-01-01  (gift, 1, 01-05) (gift, 3, 02-05) (gift, 5, 02-06)
    2      c1        open    20      2020-01-02  (gift, 1, 01-05) (sale, 5, 03-01)
    3      c2        closed  40      2020-01-02  (sale, 1, 01-06)
    4      c2        open    80      2020-01-03
    5      c3        closed  160     2020-01-03  (NULL, 1, 01-07)
"""

from __future__ import annotations

import datetime
import logging
import re
import textwrap
from collections.abc import Iterator, Sequence
from decimal import Decimal
from string import Template
from typing import Optional, Tuple

import pytest
from ehat_semantics.errors.error_classes import InvalidQueryException

from ehat.dataflow.dataflow_plan import DataflowPlanNode
from ehat.dataflow.nodes.join_to_base import JoinOnEntitiesNode
from ehat.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from ehat.protocols.sql_client import SqlClient
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from ehat.sql.render.big_query import BigQuerySqlPlanRenderer
from ehat.sql.render.clickhouse import ClickHouseSqlPlanRenderer
from ehat.sql.render.databricks import DatabricksSqlPlanRenderer
from ehat.sql.render.duckdb_renderer import DuckDbSqlPlanRenderer
from ehat.sql.render.postgres import PostgresSQLSqlPlanRenderer
from ehat.sql.render.redshift import RedshiftSqlPlanRenderer
from ehat.sql.render.snowflake import SnowflakeSqlPlanRenderer
from ehat.sql.render.sql_plan_renderer import DefaultSqlPlanRenderer
from ehat_semantic_interfaces.parsing.dir_to_model import parse_yaml_files_to_validation_ready_semantic_manifest
from ehat_semantic_interfaces.parsing.objects import YamlConfigFile
from ehat_semantic_interfaces.references import SemanticModelReference
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture
from tests_ehat.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.duckdb_only

_Row = Tuple[object, ...]

_TABLES_SQL = """
CREATE TABLE $schema.fo_orders AS SELECT * FROM (VALUES
    (1, 'c1', 'open', 10, TIMESTAMP '2020-01-01'),
    (2, 'c1', 'open', 20, TIMESTAMP '2020-01-02'),
    (3, 'c2', 'closed', 40, TIMESTAMP '2020-01-02'),
    (4, 'c2', 'open', 80, TIMESTAMP '2020-01-03'),
    (5, 'c3', 'closed', 160, TIMESTAMP '2020-01-03')
) AS t (order_id, customer_id, status, amount, ordered_at);
CREATE TABLE $schema.fo_order_tags AS SELECT * FROM (VALUES
    (1, 1, 'gift', 1, TIMESTAMP '2020-01-05'),
    (2, 1, 'gift', 3, TIMESTAMP '2020-02-05'),
    (3, 1, 'gift', 5, TIMESTAMP '2020-02-06'),
    (4, 2, 'gift', 1, TIMESTAMP '2020-01-05'),
    (5, 2, 'sale', 5, TIMESTAMP '2020-03-01'),
    (6, 3, 'sale', 1, TIMESTAMP '2020-01-06'),
    (7, 5, NULL, 1, TIMESTAMP '2020-01-07'),
    (8, NULL, 'gift', 9, TIMESTAMP '2020-01-05')
) AS t (tag_id, order_id, tag_name, weight, tagged_at);
CREATE TABLE $schema.fo_labels AS SELECT * FROM (VALUES
    ('gift', 'promo', 'new'), ('sale', 'promo', 'old')
) AS t (label_name, label_group, status);
CREATE TABLE $schema.fo_order_notes AS SELECT * FROM (VALUES
    (1, 1, 'a', 'internal'), (2, 4, 'b', 'internal'), (3, 4, 'b', 'public')
) AS t (note_id, order_id, author, type);
CREATE TABLE $schema.fo_customers AS SELECT * FROM (VALUES
    ('c1', 'east'), ('c2', 'west'), ('c3', 'west')
) AS t (customer_id, region);
CREATE TABLE $schema.fo_reviews AS SELECT * FROM (VALUES
    (1, 'c1', TIMESTAMP '2020-01-04'), (2, 'c2', TIMESTAMP '2020-01-05')
) AS t (review_id, customer_id, reviewed_at);
CREATE TABLE $schema.fo_review_votes AS SELECT * FROM (VALUES
    (1, 1, 'up'), (2, 1, 'up'), (3, 2, 'down')
) AS t (vote_id, review_id, direction);
"""

_MANIFEST_YAML = """
project_configuration:
  time_spines:
    - node_relation: {alias: mf_time_spine, schema_name: $schema}
      primary_column: {name: ds, time_granularity: day}
---
semantic_model:
  name: orders
  node_relation: {schema_name: $schema, alias: fo_orders}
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
---
semantic_model:
  name: order_tags
  node_relation: {schema_name: $schema, alias: fo_order_tags}
  entities:
    - {name: tag, type: primary, expr: tag_id}
    - {name: order, type: foreign, expr: order_id, related_name: tags}
    - {name: label, type: foreign, expr: tag_name}
  defaults: {agg_time_dimension: tagged_at}
  measures:
    - {name: tag_count, expr: "1", agg: sum, create_metric: true}
  dimensions:
    - {name: tag_name, type: categorical}
    - {name: weight, type: categorical}
    - {name: is_heavy, type: categorical, expr: weight > 2}
    - {name: tagged_at, type: time, type_params: {time_granularity: day}}
---
semantic_model:
  name: labels
  node_relation: {schema_name: $schema, alias: fo_labels}
  entities:
    - {name: label, type: primary, expr: label_name}
  dimensions:
    - {name: label_group, type: categorical}
    - {name: status, type: categorical}
---
semantic_model:
  name: order_notes
  node_relation: {schema_name: $schema, alias: fo_order_notes}
  entities:
    - {name: note, type: primary, expr: note_id}
    - {name: order, type: foreign, expr: order_id}
  dimensions:
    - {name: author, type: categorical}
    # A SQL word in some engines.
    - {name: type, type: categorical}
---
semantic_model:
  name: customers
  node_relation: {schema_name: $schema, alias: fo_customers}
  entities:
    - {name: customer, type: primary, expr: customer_id}
  dimensions:
    - {name: region, type: categorical}
---
semantic_model:
  name: reviews
  node_relation: {schema_name: $schema, alias: fo_reviews}
  defaults: {agg_time_dimension: reviewed_at}
  primary_entity: review_event
  entities:
    - {name: review, type: unique, expr: review_id}
    - {name: customer, type: foreign, expr: customer_id}
  measures:
    - {name: reviews, expr: "1", agg: sum, create_metric: true}
  dimensions:
    - {name: reviewed_at, type: time, type_params: {time_granularity: day}}
---
semantic_model:
  name: review_votes
  node_relation: {schema_name: $schema, alias: fo_review_votes}
  entities:
    - {name: vote, type: primary, expr: vote_id}
    - {name: review, type: foreign, expr: review_id}
  dimensions:
    - {name: direction, type: categorical}
---
metric:
  name: gift_revenue
  type: simple
  type_params: {measure: revenue}
  filter: "EXISTS(order__tags WHERE tag_name = 'gift')"
---
metric:
  name: sale_revenue
  type: simple
  type_params: {measure: revenue}
  filter: "EXISTS(order__tags WHERE tag_name = 'sale')"
---
metric:
  name: gift_share
  type: ratio
  type_params:
    numerator: {name: orders, alias: gift_orders, filter: "EXISTS(order__tags WHERE tag_name = 'gift')"}
    denominator: {name: orders}
---
metric:
  name: revenue_per_order
  type: ratio
  type_params: {numerator: {name: revenue}, denominator: {name: orders}}
---
metric:
  name: gift_revenue_per_order
  type: ratio
  type_params: {numerator: {name: revenue}, denominator: {name: orders}}
  filter: "EXISTS(order__tags WHERE tag_name = 'gift')"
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
  name: review_rate
  type: conversion
  type_params:
    conversion_type_params:
      base_measure: orders
      conversion_measure: reviews
      entity: customer
      window: 7 days
---
metric:
  name: sale_review_rate
  type: conversion
  type_params:
    conversion_type_params:
      base_measure: {name: orders, filter: "EXISTS(order__tags WHERE tag_name = 'sale')"}
      conversion_measure: {name: reviews, filter: "EXISTS(review__review_votes WHERE direction = 'up')"}
      entity: customer
      window: 7 days
"""

_IS_GIFT = "EXISTS(order__tags WHERE tag_name = 'gift')"
_IS_SALE = "EXISTS(order__tags WHERE tag_name = 'sale')"
_IS_OPEN = "{{ Dimension('order__status') }} = 'open'"
_UNTIL_DAY_4 = "{{ TimeDimension('metric_time', 'day') }} <= '2020-01-04'"

_DAY_1, _DAY_2, _DAY_3 = (datetime.datetime(2020, 1, day) for day in (1, 2, 3))


@pytest.fixture
def engine(it_helpers: IntegrationTestHelpers) -> Iterator[EhatEngine]:
    """An engine for the orders and tags in the description of this file."""
    schema = it_helpers.source_schema
    table_names = ("orders", "order_tags", "labels", "order_notes", "customers", "reviews", "review_votes")

    def drop_tables() -> None:
        for table_name in table_names:
            it_helpers.sql_client.execute(f"DROP TABLE IF EXISTS {schema}.fo_{table_name}")

    drop_tables()
    # `_check_rows` runs queries for PostgreSQL, and this is the only function in them that DuckDB doesn't have.
    it_helpers.sql_client.execute("CREATE OR REPLACE MACRO make_interval(days := 0) AS to_days(CAST(days AS INTEGER))")
    for statement in Template(_TABLES_SQL).substitute(schema=schema).strip().split(";")[:-1]:
        it_helpers.sql_client.execute(statement)
    yield _create_engine(it_helpers, _MANIFEST_YAML)
    drop_tables()
    it_helpers.sql_client.execute("DROP MACRO make_interval")


def _create_engine(it_helpers: IntegrationTestHelpers, manifest_yaml: str) -> EhatEngine:
    manifest = parse_yaml_files_to_validation_ready_semantic_manifest(
        [
            YamlConfigFile(
                filepath="orders.yaml",
                contents=Template(textwrap.dedent(manifest_yaml)).substitute(schema=it_helpers.source_schema),
            )
        ]
    ).semantic_manifest
    return EhatEngineTestFixture.from_parameters(it_helpers.sql_client, manifest).ehat_engine


def _sorted_rows(rows: Sequence[_Row]) -> Sequence[_Row]:
    """Sort the rows and use the same type for all numbers. Numbers from different aggregations differ in type."""
    return sorted(
        (tuple(float(str(value)) if type(value) in (int, Decimal) else value for value in row) for row in rows), key=str
    )


def _check_rows(
    engine: EhatEngine,
    sql_client: SqlClient,
    metric_names: Sequence[str],
    where: Sequence[str],
    expected_rows: Sequence[_Row],
    group_by_names: Sequence[str] = (),
    last_day: Optional[datetime.datetime] = None,
) -> None:
    """Check the result with and without optimizers, and for the SQL of another engine that DuckDB can run too."""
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
                time_constraint_start=_DAY_1 if last_day else None,
                time_constraint_end=last_day,
                sql_optimization_level=level,
                dataflow_plan_optimizations=optimizations,
            )
        )
        sql_plan = result.convert_to_sql_plan_result.sql_plan
        for sql in (result.sql_statement.sql, PostgresSQLSqlPlanRenderer().render_sql_plan(sql_plan).sql):
            rows = sql_client.query(sql).rows
            if _sorted_rows(rows) != _sorted_rows(expected_rows):
                pytest.fail(f"With {level} and {optimizations}, expected {expected_rows}, got {rows} from\n{sql}")


def test_order_with_many_matching_tags_is_counted_once(engine: EhatEngine, it_helpers: IntegrationTestHelpers) -> None:
    """Orders 1 and 2 are gifts. A join would repeat order 1, as the data has 3 matching tags for it."""
    _check_rows(engine, it_helpers.sql_client, ("orders", "revenue"), (_IS_GIFT,), ((2, 30),))

    schema = it_helpers.source_schema
    joined = it_helpers.sql_client.query(
        f"""
        SELECT COUNT(*), SUM(o.amount)
        FROM {schema}.fo_orders o LEFT JOIN {schema}.fo_order_tags t ON o.order_id = t.order_id
        WHERE t.tag_name = 'gift'
        """
    )
    if _sorted_rows(joined.rows) != [(4.0, 50.0)]:
        pytest.fail(f"Expected order 1 to be repeated 3 times by a join, got {joined.rows}")


@pytest.mark.parametrize(
    "where, expected_revenue",
    (
        ((_IS_GIFT,), 30),
        # Orders 3, 4 and 5. Order 2 also has a sale tag, but it's tagged gift.
        ((f"NOT {_IS_GIFT}",), 280),
        (("EXISTS(order__tags)",), 230),
        (("NOT EXISTS(order__tags)",), 80),
        # Some tag other than gift. The name of the tag of order 5 isn't known.
        (("EXISTS(order__tags WHERE tag_name <> 'gift')",), 60),
        (("EXISTS(order__tags WHERE tag_name <> 'gift' OR tag_name IS NULL)",), 220),
        # Only gift tags.
        (("EXISTS(order__tags) AND NOT EXISTS(order__tags WHERE tag_name <> 'gift' OR tag_name IS NULL)",), 10),
        # One `EXISTS` is about one tag. Order 2 has a gift tag and a heavy tag, but no heavy gift tag.
        (("EXISTS(order__tags WHERE tag_name = 'gift' AND weight > 2)",), 10),
        ((f"{_IS_GIFT} AND EXISTS(order__tags WHERE weight > 2)",), 30),
        ((_IS_GIFT, "EXISTS(order__tags WHERE weight > 2)"), 30),
        ((f"{_IS_GIFT} AND {_IS_SALE}",), 20),
        ((f"{_IS_GIFT} OR {_IS_SALE}",), 70),
        ((f"NOT ({_IS_GIFT} OR {_IS_SALE})",), 240),
        (("EXISTS(order__tags WHERE tag_name IN ('gift', 'sale'))",), 70),
        # Order 4 is open and has no tags.
        ((f"{_IS_GIFT} OR {_IS_OPEN}",), 110),
        ((f"{_IS_GIFT} AND {_IS_OPEN}",), 30),
        ((f"{_IS_SALE} OR {_IS_OPEN}", "{{ Dimension('customer__region') }} = 'west'"), 120),
        ((f"CASE WHEN {_IS_GIFT} THEN 'gift' ELSE {{{{ Dimension('order__status') }}}} END = 'closed'",), 200),
        ((f"({_IS_GIFT}) = ({_IS_SALE})",), 260),
        (("EXISTS(order__tags WHERE is_heavy)",), 30),
        (("EXISTS(order__tags WHERE tagged_at >= '2020-02-01' AND tagged_at < '2020-03-01')",), 10),
        (("EXISTS(order__tags WHERE tagged_at = '2020-01-06')",), 40),
        (("EXISTS(order__tags WHERE DATE_TRUNC('month', tagged_at) = '2020-03-01')",), 20),
        (("EXISTS(order__tags WHERE DATE_DIFF('day', TIMESTAMP '2020-01-01', tagged_at) > 40)",), 20),
        (("EXISTS(order__tags WHERE extract(month from tagged_at) = 1)",), 230),
        (("EXISTS(order__tags WHERE tagged_at AT TIME ZONE 'UTC' >= DATE '2020-02-02')",), 30),
        (("EXISTS(order__tags WHERE TRIM(LEADING 'g' FROM tag_name) = 'ift')",), 30),
        (("EXISTS(order__tags WHERE regexp_matches(tag_name, '^s'))",), 60),
        # This operator isn't in the default dialect of the parser.
        (("EXISTS(order__tags WHERE tag_name ~ 's.*')",), 60),
        (("exists ( ORDER__TAGS where TAG_NAME = 'gift' and \"tag_name\" <> ') -- it''s' )",), 30),
        # The entities of a tag.
        (("EXISTS(order__tags WHERE tag = 6 AND label = 'sale')",), 40),
        # One link further.
        (("EXISTS(order__tags WHERE label__label_group = 'promo')",), 70),
        (("EXISTS(order__tags WHERE label__status = 'old' AND label__label_group = 'promo' AND weight = 1)",), 40),
        # Two collections, and the entity of another model.
        ((f"{_IS_GIFT} AND EXISTS(order__order_notes WHERE author = 'a')",), 10),
        (("EXISTS(order__order_notes WHERE type = 'public')",), 80),
        (("EXISTS(customer__reviews)",), 150),
        # Customers that have a closed order. This is about the metric's own table.
        (("EXISTS(customer__orders WHERE status = 'closed')",), 280),
        (("{{ Metric('tag_count', ['order']) }} >= 3",), 10),
        (("{{ Metric('tag_count', ['order']) }} >= 2", _IS_SALE), 20),
    ),
)
def test_predicate(  # noqa: D103
    engine: EhatEngine, it_helpers: IntegrationTestHelpers, where: Sequence[str], expected_revenue: Optional[int]
) -> None:
    _check_rows(engine, it_helpers.sql_client, ("revenue",), where, ((expected_revenue,),))


@pytest.mark.parametrize(
    "metric_names, group_by_names, where, expected_rows",
    (
        (("average_amount", "buyers"), (), (_IS_GIFT,), ((15, 1),)),
        (("revenue",), ("customer__region",), (_IS_SALE,), (("east", 20), ("west", 40))),
        (("revenue",), ("order",), (_IS_GIFT,), ((1, 10), (2, 20))),
        # Different filters in the definitions of the metrics. The shared query must not mix them.
        (("gift_revenue", "sale_revenue", "revenue"), (), (), ((30, 60, 310),)),
        (("gift_revenue", "sale_revenue"), (), (_IS_OPEN,), ((30, 20),)),
        (
            ("gift_revenue", "sale_revenue"),
            ("order__status",),
            (),
            (("open", 30, 20), ("closed", None, 40)),
        ),
        (("gift_share",), (), (), ((2 / 5,),)),
        (("gift_share",), (), (_IS_SALE,), ((1 / 2,),)),
        (("gift_revenue_per_order",), (), (), ((15,),)),
        (("revenue_per_order",), (), (_IS_SALE,), ((30,),)),
        # The latest day is chosen first, as with other filters in a query. Orders 4 and 5 are from that day.
        (("latest_revenue",), (), (_IS_GIFT,), ((None,),)),
        (("latest_revenue",), (), ("EXISTS(order__tags WHERE weight = 1)",), ((160,),)),
        (("revenue_to_date",), (), (_IS_GIFT,), ((30,),)),
        (("revenue_last_2_days",), ("metric_time__day",), (_IS_GIFT,), ((_DAY_1, 10), (_DAY_2, 30), (_DAY_3, 20))),
        (("revenue_change",), ("metric_time__day",), (_IS_GIFT,), ((_DAY_1, 10), (_DAY_2, 10), (_DAY_3, None))),
        # Customer c1 has 30 of gift revenue.
        (("revenue",), (), ("{{ Metric('gift_revenue', ['customer']) }} > 5",), ((30,),)),
        # Without metrics, and through two entities. Customers c1 and c3 have a review.
        ((), ("order__status",), (_IS_GIFT,), (("open",),)),
        (("tag_count",), (), ("EXISTS(order__customer__reviews)",), ((6,),)),
        # Also the tag without an order.
        (("tag_count",), (), ("NOT EXISTS(order__customer__reviews)",), ((2,),)),
        # All tags of the orders with a gift tag.
        (("tag_count",), (), (_IS_GIFT,), ((5,),)),
        # The review of c1 follows order 2 and the review of c2 follows order 4, which has no tags.
        (("review_rate",), (), (), ((2 / 5,),)),
        (("review_rate",), (), (_IS_SALE,), ((1 / 2,),)),
        # Only sales can be matched, so c2's review would follow order 3. It has no upvotes though.
        (("sale_review_rate",), (), (), ((1 / 2,),)),
    ),
)
def test_metric_types(  # noqa: D103
    engine: EhatEngine,
    it_helpers: IntegrationTestHelpers,
    metric_names: Sequence[str],
    group_by_names: Sequence[str],
    where: Sequence[str],
    expected_rows: Sequence[_Row],
) -> None:
    _check_rows(engine, it_helpers.sql_client, metric_names, where, expected_rows, group_by_names)


@pytest.mark.parametrize(
    "metric_name, expected_rows",
    (
        ("revenue", ((_DAY_1, 10), (_DAY_2, 20))),
        ("revenue_to_date", ((_DAY_1, 10), (_DAY_2, 30), (_DAY_3, 30))),
        ("daily_orders", ((_DAY_1, 1), (_DAY_2, 1), (_DAY_3, 0))),
        ("previous_daily_orders", ((_DAY_1, 0), (_DAY_2, 1), (_DAY_3, 1))),
    ),
)
def test_time_range(  # noqa: D103
    engine: EhatEngine, it_helpers: IntegrationTestHelpers, metric_name: str, expected_rows: Sequence[_Row]
) -> None:
    _check_rows(
        engine,
        it_helpers.sql_client,
        (metric_name,),
        (_IS_GIFT,),
        expected_rows,
        ("metric_time__day",),
        last_day=_DAY_3,
    )


@pytest.mark.parametrize(
    "metric_name, group_by_names",
    (
        ("daily_orders", ("metric_time__day", "order")),
        # This one uses an existence join for the filled dates. See `OffsetSpineFilter`.
        ("previous_daily_orders", ("metric_time__day",)),
        ("previous_daily_orders", ("metric_time__day", "order")),
        ("revenue_change", ("metric_time__day", "order")),
        ("review_rate", ("metric_time__day",)),
    ),
)
@pytest.mark.parametrize(
    "where, where_for_entity",
    (
        (_IS_GIFT, "{{ Entity('order') }} IN (1, 2)"),
        ("EXISTS(order__tags WHERE weight = 99)", "{{ Entity('order') }} IN (99)"),
        (
            f"{_IS_GIFT} OR {{{{ TimeDimension('metric_time', 'day') }}}} = '2020-01-03'",
            "{{ Entity('order') }} IN (1, 2) OR {{ TimeDimension('metric_time', 'day') }} = '2020-01-03'",
        ),
        (
            f"{_IS_GIFT} OR {{{{ Dimension('order__status') }}}} = 'closed'",
            "{{ Entity('order') }} IN (1, 2) OR {{ Dimension('order__status') }} = 'closed'",
        ),
    ),
    ids=("gift", "no_match", "gift_or_day_3", "gift_or_closed"),
)
def test_same_as_filter_on_the_entity(
    engine: EhatEngine,
    it_helpers: IntegrationTestHelpers,
    metric_name: str,
    group_by_names: Sequence[str],
    where: str,
    where_for_entity: str,
) -> None:
    """A filter for tags has to be the same as one that lists the orders, also when dates without orders are added."""
    expected = engine.query(
        EhatQueryRequest.create(
            metric_names=(metric_name,),
            group_by_names=group_by_names,
            where_constraints=(where_for_entity, _UNTIL_DAY_4),
        )
    ).result_df
    if expected is None or (len(expected.rows) == 0 and "99" not in where):
        pytest.fail("There are no rows to compare")
    _check_rows(engine, it_helpers.sql_client, (metric_name,), (where, _UNTIL_DAY_4), expected.rows, group_by_names)


@pytest.mark.parametrize(
    "where, message",
    (
        # A column of the order. In SQL, this could silently be true for each open order that has any tag.
        ("EXISTS(order__tags WHERE status = 'open')", "status can't be used here(.|\n)*tag_name, weight"),
        ("EXISTS(order__tags WHERE order__tags.tag_name = 'gift')", "order__tags can't be used here"),
        ("EXISTS(order__tags WHERE lower(nme) = 'gift')", "nme can't be used here"),
        ("EXISTS(order__tags WHERE nme ~ 'gift')", "nme can't be used here"),
        ("EXISTS(order__tags WHERE order__status = 'open')", "order__status can't be used here"),
        ('EXISTS(order__tags WHERE tag_name = "gift")', "Use single quotes"),
        ("EXISTS(order__tags WHERE COUNT(*) > 2)", "can't have an aggregation"),
        ("EXISTS(order__tags WHERE weight IN (SELECT 1))", "can't have a SELECT"),
        ("EXISTS(order__tags WHERE {{ Dimension('order__tag_name') }} = 'gift')", "without braces"),
        ("{{ EXISTS(order__tags) }}", "isn't in braces"),
        ("EXISTS(tags WHERE tag_name = 'gift')", "needs the entity"),
        (
            "EXISTS(order__tag WHERE tag_name = 'gift')",
            "There is no `order__tag`(.|\n)*`order__tags`, `order__order_notes`",
        ),
        ("EXISTS(review__review_votes)", "Entity\\('review'\\)"),
        # Used like a field of the order.
        ("{{ Dimension('order__tag_name') }} = 'gift'", "EXISTS\\(order__tags WHERE tag_name = ...\\)"),
        ("{{ TimeDimension('order__tagged_at', 'month') }} = '2020-01-01'", "EXISTS\\(order__tags WHERE tagged_at"),
    ),
)
def test_invalid_filters(engine: EhatEngine, where: str, message: str) -> None:
    """These are found when the query is parsed, without a plan."""
    with pytest.raises(InvalidQueryException, match=message):
        engine._query_parser.parse_and_validate_query(metric_names=("orders",), where_constraint_strs=(where,))


def test_invalid_filter_in_metric_definition(it_helpers: IntegrationTestHelpers) -> None:
    """The filter of a metric is checked like one in a query."""
    engine = _create_engine(
        it_helpers,
        _MANIFEST_YAML.replace(
            "filter: \"EXISTS(order__tags WHERE tag_name = 'sale')", 'filter: "EXISTS(order__tags WHERE status = 1)'
        ),
    )
    with pytest.raises(InvalidQueryException, match="status can't be used here"):
        engine._query_parser.parse_and_validate_query(metric_names=("sale_revenue",))


@pytest.mark.parametrize("condition, expected_count", (("weight = 1", 1), ("weight > RANDOM()", 2)))
def test_shared_rows_of_random_condition(engine: EhatEngine, condition: str, expected_count: int) -> None:
    """The metric compares two days. Their rows can only be read once if they would be the same each time."""
    sql = engine.explain(
        EhatQueryRequest.create(
            metric_names=("revenue_change",),
            group_by_names=("metric_time__day",),
            where_constraints=(f"EXISTS(order__tags WHERE {condition})",),
            dataflow_plan_optimizations=frozenset((DataflowPlanOptimization.COMMON_SUBGRAPH_DEDUPLICATION,)),
        )
    ).sql_statement.sql
    if sql.count(condition) != expected_count:
        pytest.fail(f"Expected the condition {expected_count} times in\n{sql}")


def test_sql_of_the_warehouse(engine: EhatEngine, it_helpers: IntegrationTestHelpers) -> None:
    """An `EXISTS` that reads a table isn't changed."""
    table = f"{it_helpers.source_schema}.fo_order_tags"
    where = f"EXISTS (SELECT 1 FROM {table} AS t WHERE t.tag_id = {{{{ Entity('order') }}}} AND t.tag_name = 'sale')"
    _check_rows(engine, it_helpers.sql_client, ("revenue",), (where,), ((160,),))


def test_table_with_the_name_of_a_collection(engine: EhatEngine, it_helpers: IntegrationTestHelpers) -> None:
    """With a SELECT, `order__tags` is the table of the warehouse."""
    it_helpers.sql_client.execute("CREATE TEMPORARY TABLE order__tags AS SELECT 4 AS order_id")
    where = "EXISTS (SELECT 1 FROM order__tags AS t WHERE t.order_id = {{ Entity('order') }})"
    _check_rows(engine, it_helpers.sql_client, ("revenue",), (where,), ((80,),))
    it_helpers.sql_client.execute("DROP TABLE order__tags")


def test_metric_without_the_entity(engine: EhatEngine) -> None:
    """Reviews don't have an order. Skipping the filter for them would be a silently wrong result."""
    with pytest.raises(InvalidQueryException, match="SimpleMetric\\('reviews'\\)"):
        engine.explain(EhatQueryRequest.create(metric_names=("orders", "reviews"), where_constraints=(_IS_GIFT,)))


def test_field_in_two_models(it_helpers: IntegrationTestHelpers) -> None:
    """A field one link further isn't clear if two models have it."""
    manifest_yaml = (
        _MANIFEST_YAML
        + """---
semantic_model:
  name: more_labels
  node_relation: {schema_name: $schema, alias: fo_labels}
  primary_entity: other_label
  entities: [{name: label, type: unique, expr: label_name}]
  dimensions: [{name: label_group, type: categorical}]
"""
    )
    engine = _create_engine(it_helpers, manifest_yaml)
    with pytest.raises(
        InvalidQueryException, match="`label__label_group` isn't clear(.|\n)*`labels` and `more_labels`"
    ):
        engine.explain(
            EhatQueryRequest.create(
                metric_names=("orders",), where_constraints=("EXISTS(order__tags WHERE label__label_group = 'promo')",)
            )
        )


@pytest.mark.parametrize(
    "old, new, message",
    (
        (
            "- {name: weight, type: categorical}",
            """- {name: valid_from, type: time, type_params: {time_granularity: day, validity_params: {is_start: true}}}
    - {name: valid_to, type: time, type_params: {time_granularity: day, validity_params: {is_end: true}}}""",
            "only valid for a period",
        ),
        (
            "{name: tagged_at, type: time, type_params",
            "{name: tagged_at, type: time, is_partition: true, type_params",
            "partitions",
        ),
    ),
)
def test_models_that_need_more_than_the_entity(
    it_helpers: IntegrationTestHelpers, old: str, new: str, message: str
) -> None:
    """If the entity isn't enough to find the rows, the filter could have a wrong result."""
    engine = _create_engine(it_helpers, _MANIFEST_YAML.replace(old, new))
    with pytest.raises(InvalidQueryException, match=message):
        engine.explain(EhatQueryRequest.create(metric_names=("orders",), where_constraints=(_IS_GIFT,)))
    # The hint for a field must not suggest a filter that's an error.
    with pytest.raises(InvalidQueryException) as exception_info:
        engine.explain(EhatQueryRequest.create(metric_names=("orders",), group_by_names=("order__tag_name",)))
    if "EXISTS" in str(exception_info.value):
        pytest.fail(f"Unexpected hint in {exception_info.value}")


@pytest.mark.parametrize(
    "new_dimension",
    (
        "{name: label_group, type: categorical, is_partition: true}",
        "{name: valid_from, type: time, type_params: {time_granularity: day, validity_params: {is_start: true}}}",
    ),
)
def test_linked_model_that_needs_more_than_the_entity(it_helpers: IntegrationTestHelpers, new_dimension: str) -> None:
    """The same for a model one link further. A label of an old partition must not match."""
    engine = _create_engine(it_helpers, _MANIFEST_YAML.replace("{name: label_group, type: categorical}", new_dimension))
    (tags,) = (item for item in engine.list_collections(["orders"]) if item.dunder_name == "order__tags")
    if any(field_name.startswith("label__") for field_name in tags.field_names):
        pytest.fail(f"Unexpected fields: {tags.field_names}")
    with pytest.raises(InvalidQueryException, match="label__status can't be used here"):
        engine.explain(
            EhatQueryRequest.create(
                metric_names=("orders",), where_constraints=("EXISTS(order__tags WHERE label__status = 'old')",)
            )
        )


@pytest.mark.parametrize("group_by_name", ("order__tag_name", "order__tags__tag_name", "order__tagged_at__month"))
def test_group_by_is_rejected(engine: EhatEngine, group_by_name: str) -> None:  # noqa: D103
    for metric_name in ("orders", "gift_share"):
        with pytest.raises(InvalidQueryException, match="There can be many of those for each `order`"):
            engine.explain(EhatQueryRequest.create(metric_names=(metric_name,), group_by_names=(group_by_name,)))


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
def test_rendered_match(engine: EhatEngine, renderer: DefaultSqlPlanRenderer, level: SqlOptimizationLevel) -> None:
    """All engines quote the names that are SQL words, in the join and in the condition. Only DuckDB can run here."""
    sql_plan = engine.explain(
        EhatQueryRequest.create(
            metric_names=("revenue",),
            where_constraints=("EXISTS(order__order_notes WHERE type = 'public')",),
            sql_optimization_level=level,
        )
    ).convert_to_sql_plan_result.sql_plan
    sql = renderer.render_sql_plan(sql_plan).sql
    # e.g. `orders.order_id = distinct_order."order"` and `"type" = 'public'`
    if re.search(r"= \w+\.([`\"])order\1", sql, re.IGNORECASE) is None:
        pytest.fail(f"Expected a match of orders and notes in\n{sql}")
    if re.search(r"([`\"])type\1 = 'public'", sql, re.IGNORECASE) is None:
        pytest.fail(f"Expected a quoted name in the condition in\n{sql}")


def test_nodes_from_an_earlier_query(
    engine: EhatEngine, it_helpers: IntegrationTestHelpers, caplog: pytest.LogCaptureFixture
) -> None:
    """The plan of the second query has nodes of the first one, with the same IDs as new nodes. Each needs its own CTE."""
    results = []
    for metric_names, level in (
        (("gift_share", "revenue_last_2_days"), SqlOptimizationLevel.O5),
        (("review_rate", "sale_review_rate"), SqlOptimizationLevel.O5),
        (("review_rate", "sale_review_rate"), SqlOptimizationLevel.O0),
    ):
        results.append(
            engine.explain(
                EhatQueryRequest.create(
                    metric_names=metric_names,
                    group_by_names=("metric_time__month", "customer__region", "order__status"),
                    where_constraints=(_IS_GIFT,),
                    time_constraint_start=_DAY_1,
                    time_constraint_end=_DAY_3,
                    sql_optimization_level=level,
                    dataflow_plan_optimizations=frozenset(),
                )
            )
        )
    # The engine would log the exception and use SQL with fewer optimizations instead.
    if any("Got an exception" in record.getMessage() for record in caplog.records):
        pytest.fail("An optimizer failed")
    _, optimized_result, expected_result = results
    rows, expected_rows = (
        _sorted_rows(it_helpers.sql_client.query(result.sql_statement.sql).rows)
        for result in (optimized_result, expected_result)
    )
    if rows != expected_rows:
        pytest.fail(f"Expected {expected_rows}, got {rows} from\n{optimized_result.sql_statement.sql}")


def test_queried_models(engine: EhatEngine) -> None:
    """The query and its dataflow plan include the models that are only read for the filter."""
    where = "EXISTS(order__tags WHERE label__label_group = 'promo')"
    query_models = engine._query_parser.parse_and_validate_query(
        metric_names=("orders",), where_constraint_strs=(where,)
    ).queried_semantic_models
    plan_models = engine.explain(
        EhatQueryRequest.create(metric_names=("orders",), where_constraints=(where,))
    ).dataflow_plan.source_semantic_models
    for models in (query_models, plan_models):
        if {model.semantic_model_name for model in models} != {"orders", "order_tags", "labels"}:
            pytest.fail(f"Unexpected models: {models}")

    # A plan for filled dates tests the filter in a join as well.
    nodes: list[DataflowPlanNode] = [
        engine.explain(
            EhatQueryRequest.create(
                metric_names=("previous_daily_orders",),
                group_by_names=("metric_time__day",),
                where_constraints=(_IS_GIFT, _UNTIL_DAY_4),
            )
        ).dataflow_plan.sink_node
    ]
    for node in nodes:
        nodes.extend(node.parent_nodes)
    join_models = {node._input_semantic_models for node in nodes if node.node_type is JoinOnEntitiesNode}
    if join_models != {(SemanticModelReference("order_tags"),)}:
        pytest.fail(f"Unexpected models: {join_models}")


def test_listed_collections(engine: EhatEngine) -> None:
    """Collections are listed with their fields and not with the items for the group-by."""
    path_to_fields = {
        collection.dunder_name: set(collection.field_names) for collection in engine.list_collections(["orders"])
    }
    if path_to_fields != {
        "order__tags": {
            *("tag_name", "weight", "is_heavy", "tagged_at", "tag", "label"),
            *("label__label_group", "label__status"),
        },
        "order__order_notes": {"author", "type", "note"},
        "customer__orders": {"ordered_at", "status", "order"},
        "customer__reviews": {"reviewed_at", "review"},
    }:
        pytest.fail(f"Unexpected collections: {path_to_fields}")
    group_bys = engine.list_group_bys(metric_names=["orders"])
    if any("tag" in str(group_by) and not group_by.groups_can_overlap for group_by in group_bys):
        pytest.fail("Collections must not be listed as a normal group-by")

    # Reviews don't have an order.
    common_paths = {collection.dunder_name for collection in engine.list_collections(["orders", "reviews"])}
    if common_paths != {"customer__orders", "customer__reviews"}:
        pytest.fail(f"Unexpected collections: {common_paths}")

    # Only some of the metrics have `customer`. All of them have `order__customer`.
    common_paths = {collection.dunder_name for collection in engine.list_collections(["orders", "tag_count"])}
    if common_paths != {"order__tags", "order__order_notes", "order__customer__orders", "order__customer__reviews"}:
        pytest.fail(f"Unexpected collections: {common_paths}")

    for collection in engine.list_collections(["orders"]):
        engine._query_parser.parse_and_validate_query(
            metric_names=("orders",), where_constraint_strs=(collection.filter_example,)
        )
