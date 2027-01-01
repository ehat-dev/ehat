"""Tests categorical dimensions that are defined with a lookup such as `exists: order__tags`.

The orders and tags are the ones in `test_exists_filters.py`. Items 1 and 2 are from order 1, item 3 is from order 4, and item
4 has no order:

    item  order  amount
    1     1      5
    2     1      7
    3     4      11
    4     NULL   13
"""

from __future__ import annotations

import datetime
import json
import logging
import re
from collections.abc import Iterator, Sequence

import pytest
from ehat_semantics.errors.error_classes import SemanticManifestConfigurationError, UnableToSatisfyQueryError
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration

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
from tests_ehat.integration.conftest import IntegrationTestHelpers
from tests_ehat.integration.query_output.test_exists_filters import (
    _DAY_1,
    _DAY_2,
    _DAY_3,
    _MANIFEST_YAML,
    _UNTIL_DAY_4,
    _check_rows,
    _create_engine,
    _Row,
)
from tests_ehat.integration.query_output.test_exists_filters import (  # noqa: F401
    engine as engine_without_lookups,
)
from tests_ehat.integration.query_output.test_exists_filters_with_roles import _YAML as ROLES_YAML
from tests_ehat.integration.query_output.test_exists_filters_with_roles import (
    _create_engine as create_engine_with_roles,
)
from tests_ehat.integration.query_output.test_exists_filters_with_roles import engine as engine_with_roles  # noqa: F401

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.duckdb_only

_ORDER_STATUS = "    - {name: status, type: categorical}\n---\nsemantic_model:\n  name: order_tags\n"
_CUSTOMER_REGION = "    - {name: region, type: categorical}\n"
_LABEL_GROUP = "    - {name: label_group, type: categorical}\n"
_HAS_GIFT_TAG = """{name: has_gift_tag, exists: order__tags, where: "tag_name = 'gift'"}"""
_ORDER_DIMENSIONS = f"""    - name: is_gift
      type: categorical
      lookups:
        - {{name: is_gift, exists: order__tags, where: "tag_name = 'gift'"}}
    # The same without a lookup, to compare.
    - {{name: is_order_1_or_2, type: categorical, expr: "order_id IN (1, 2)"}}
    - name: kind
      type: categorical
      lookups:
        - {_HAS_GIFT_TAG}
        - {{name: has_large_tag, exists: ORDER__TAGS, where: weight = 5}}
        - {{name: has_tag, exists: order__tags}}
      expr: >
        CASE
          WHEN has_gift_tag AND has_large_tag THEN 'large gift'
          WHEN NOT has_tag THEN 'no tags (EXISTS(order__tags))'
          ELSE status
        END
    - {{name: is_gift_or_closed, type: categorical, lookups: [{_HAS_GIFT_TAG}], expr: "has_gift_tag OR status = 'closed'"}}
    - {{name: is_not_gift, type: categorical, lookups: [{_HAS_GIFT_TAG}], expr: NOT has_gift_tag}}
    - name: gift_or_other
      type: categorical
      lookups: [{_HAS_GIFT_TAG}]
      expr: "CASE WHEN has_gift_tag THEN 'gift' ELSE 'other' END"
    - name: gift_or_status
      type: categorical
      lookups: [{_HAS_GIFT_TAG}]
      expr: "CASE WHEN has_gift_tag THEN 'gift' ELSE status END"
    - name: has_public_note
      type: categorical
      lookups: [{{name: has_public_note, exists: order__order_notes, where: "type = 'public'"}}]
    - name: has_popular_label
      type: categorical
      lookups: [{{name: has_popular_label, exists: order__tags, where: label__is_popular}}]
    - name: has_unpopular_label
      type: categorical
      lookups: [{{name: has_unpopular_label, exists: order__tags, where: NOT label__is_popular}}]
    - {{name: customer_has_review, type: categorical, lookups: [{{name: has_review, exists: customer__reviews}}], expr: has_review}}
    # Reads the orders of the customer to find the rows of the same model.
    - name: customer_has_gift
      type: categorical
      lookups: [{{name: has_gift_order, exists: customer__orders, where: is_gift}}]
      expr: has_gift_order
    # For the warehouse. The `amount` is a column of the orders.
    - {{name: sql_of_the_warehouse, type: categorical, expr: "EXISTS (SELECT 1 FROM $schema.fo_order_tags WHERE tag_id * 40 = amount)"}}
"""
_MANIFEST_WITH_DIMENSIONS_YAML = (
    _MANIFEST_YAML.replace(_ORDER_STATUS, _ORDER_DIMENSIONS + _ORDER_STATUS)
    .replace(
        _CUSTOMER_REGION,
        _CUSTOMER_REGION
        + "    - {name: has_gift, type: categorical, "
        + "lookups: [{name: has_gift, exists: customer__orders, where: is_gift}]}\n"
        + "    - {name: has_review, type: categorical, lookups: [{name: has_review, exists: customer__reviews}]}\n",
    )
    .replace(
        _LABEL_GROUP,
        _LABEL_GROUP
        + "    - {name: is_popular, type: categorical, "
        + "lookups: [{name: is_popular, exists: label__order_tags, where: \"tagged_at >= '2020-03-01'\"}]}\n",
    )
    + """---
semantic_model:
  name: items
  node_relation: {schema_name: $schema, alias: fo_items}
  defaults: {agg_time_dimension: sold_at}
  entities:
    - {name: item, type: primary, expr: item_id}
    - {name: order, type: foreign, expr: order_id}
  measures:
    - {name: item_amount, expr: amount, agg: sum, create_metric: true}
  dimensions:
    - {name: sold_at, type: time, expr: "TIMESTAMP '2020-01-01'", type_params: {time_granularity: day}}
---
# The only key in the table is NULL for an event without a customer.
semantic_model:
  name: events
  node_relation: {schema_name: $schema, alias: fo_events}
  primary_entity: event
  entities:
    - {name: customer, type: foreign, expr: customer_id}
  dimensions:
    - {name: is_new, type: categorical, lookups: [{name: has_order, exists: customer__orders}], expr: NOT has_order}
    - name: is_known_or_in_store
      type: categorical
      lookups: [{name: has_order, exists: customer__orders}]
      expr: "has_order OR channel = 'store'"
---
metric:
  name: daily_item_amount
  type: simple
  type_params:
    measure: {name: item_amount, join_to_timespine: true, fill_nulls_with: 0}
---
metric:
  name: gift_dimension_revenue
  type: simple
  type_params: {measure: revenue}
  filter: "{{ Dimension('order__is_gift') }}"
---
metric:
  name: gift_dimension_share
  type: ratio
  type_params:
    numerator: {name: revenue, alias: gift_part, filter: "{{ Dimension('order__is_gift') }}"}
    denominator: {name: revenue}
"""
)

_IS_GIFT = "{{ Dimension('order__is_gift') }}"
_TAG = "EACH(order__tags.tag_name)"
_DAYS_1_AND_2 = "{{ TimeDimension('metric_time', 'day') }} BETWEEN '2020-01-01' AND '2020-01-02'"
_IS_ORDER_1_OR_2 = "{{ Dimension('order__is_order_1_or_2') }}"


@pytest.fixture(autouse=True)
def fail_if_an_optimizer_fails(caplog: pytest.LogCaptureFixture) -> Iterator[None]:
    """If an optimizer raises an exception, the engine logs it and uses SQL with fewer optimizations instead."""
    yield
    if any("Got an exception" in x.getMessage() for x in caplog.get_records("call")):
        pytest.fail("An optimizer failed")


@pytest.fixture
def engine(
    engine_without_lookups: EhatEngine, it_helpers: IntegrationTestHelpers  # noqa: F811
) -> Iterator[EhatEngine]:
    """An engine for the tables in the description of this file."""
    table = f"{it_helpers.source_schema}.fo_items"
    events_table = f"{it_helpers.source_schema}.fo_events"
    it_helpers.sql_client.execute(f"DROP TABLE IF EXISTS {table}")
    it_helpers.sql_client.execute(
        f"CREATE TABLE {table} AS SELECT * FROM (VALUES (1, 1, 5), (2, 1, 7), (3, 4, 11), (4, NULL, 13)) "
        "AS t (item_id, order_id, amount)"
    )
    it_helpers.sql_client.execute(f"CREATE OR REPLACE TABLE {events_table} (customer_id VARCHAR, channel VARCHAR)")
    yield _create_engine(it_helpers, _MANIFEST_WITH_DIMENSIONS_YAML)
    it_helpers.sql_client.execute(f"DROP TABLE {table}")
    it_helpers.sql_client.execute(f"DROP TABLE {events_table}")


@pytest.fixture
def engine_with_missing_rows(engine: EhatEngine, it_helpers: IntegrationTestHelpers) -> EhatEngine:
    """Adds rows that link to nothing. Item 4 has no order, and the order of item 5 isn't in the table.

    Order 6 is a gift without a customer, and the customer of order 7 isn't in the table. Customer c9 has a review and no
    orders. An event in a store has no customer.

        item  order  amount        order  customer  status  amount
        5     99     17            6      NULL      NULL    320
        6     6      19            7      c8        open    640
        7     7      23
    """
    for table_name, rows in (
        ("fo_items", "(5, 99, 17), (6, 6, 19), (7, 7, 23)"),
        (
            "fo_orders",
            "(6, NULL, NULL, 320, TIMESTAMP '2020-01-03'), (7, 'c8', 'open', 640, TIMESTAMP '2020-01-03')",
        ),
        ("fo_order_tags", "(9, 6, 'gift', 1, TIMESTAMP '2020-01-05')"),
        ("fo_customers", "('c9', 'north')"),
        ("fo_reviews", "(3, 'c9', TIMESTAMP '2020-01-05')"),
        ("fo_events", "('c1', 'web'), (NULL, 'store')"),
    ):
        it_helpers.sql_client.execute(f"INSERT INTO {it_helpers.source_schema}.{table_name} VALUES {rows}")
    return engine


@pytest.mark.parametrize(
    "metric_names, group_by_names, where, expected_rows",
    (
        # Order 1 has three gift tags. The groups add up to 5 orders and 310.
        (("orders", "revenue"), ("order__is_gift",), (), ((True, 2, 30), (False, 3, 280))),
        (("average_amount", "buyers"), ("order__is_gift",), (), ((True, 15, 1), (False, 280 / 3, 2))),
        (
            ("revenue",),
            ("order__kind",),
            (),
            (("large gift", 30), ("no tags (EXISTS(order__tags))", 80), ("closed", 200)),
        ),
        (("revenue",), ("order__has_public_note",), (), ((True, 80), (False, 230))),
        (("revenue",), ("order__customer_has_review",), (), ((True, 150), (False, 160))),
        # Only `sale` was tagged in March.
        (("revenue",), ("order__has_popular_label",), (), ((True, 60), (False, 250))),
        (("revenue",), ("customer__has_gift",), (), ((True, 30), (False, 280))),
        (("revenue",), ("order__customer_has_gift", "order__is_gift"), (), ((True, True, 30), (False, False, 280))),
        (("revenue",), ("order__sql_of_the_warehouse",), (), ((True, 280), (False, 30))),
        (("revenue",), (), (_IS_GIFT,), ((30,),)),
        (("revenue",), (), (f"NOT {_IS_GIFT}",), ((280,),)),
        (("revenue",), (), (f"{_IS_GIFT} OR {{{{ Dimension('order__status') }}}} = 'closed'",), ((230,),)),
        # The `OR` in the `expr` has to stay together.
        (("revenue",), (), ("NOT {{ Dimension('order__is_gift_or_closed') }}",), ((80,),)),
        # With filters that have an `EXISTS`, for the same tags and for a field with a lookup.
        (("revenue",), ("order__is_gift",), ("EXISTS(order__tags WHERE tag_name = 'gift')",), ((True, 30),)),
        (("revenue",), ("order__is_gift",), ("EXISTS(customer__orders WHERE is_gift)",), ((True, 30),)),
        (
            ("gift_revenue", "gift_dimension_revenue", "sale_revenue", "revenue"),
            ("order__is_gift",),
            (),
            ((True, 30, 30, 20, 30), (False, None, None, 40, 280)),
        ),
        (("gift_dimension_share",), (), (), ((30 / 310,),)),
        # Orders 4 and 5 are from the latest day.
        (("latest_revenue",), ("order__is_gift",), (), ((False, 240),)),
        (("revenue_to_date",), ("order__is_gift",), (), ((True, 30), (False, 280))),
        (
            ("revenue_last_2_days",),
            ("metric_time__day", "order__is_gift"),
            (_UNTIL_DAY_4,),
            (
                *((_DAY_1, True, 10), (_DAY_2, True, 30), (_DAY_3, True, 20)),
                *((_DAY_2, False, 40), (_DAY_3, False, 280), (datetime.datetime(2020, 1, 4), False, 240)),
            ),
        ),
        # The review of c1 follows order 2, and the review of c2 follows order 4.
        (("review_rate",), ("order__is_gift",), (), ((True, 1 / 2), (False, 1 / 3))),
        # An item without an order isn't a gift.
        (("item_amount",), ("order__is_gift",), (), ((True, 12), (False, 24))),
        (("item_amount", "revenue"), ("order__is_gift",), (), ((True, 12, 30), (False, 24, 280))),
        # Order 5 has a tag without a name, so its label is missing and isn't popular.
        (("revenue",), ("order__has_unpopular_label",), (), ((True, 190), (False, 120))),
        # Rows that only exist to fill a date, or for the other metric, have no value.
        (
            ("daily_item_amount",),
            ("metric_time__day", "order__is_gift"),
            (_DAYS_1_AND_2,),
            ((_DAY_1, True, 12), (_DAY_1, False, 24), (_DAY_2, None, 0)),
        ),
        (
            ("daily_item_amount",),
            ("metric_time__day", "order__is_gift"),
            (_DAYS_1_AND_2, f"NOT {_IS_GIFT}"),
            ((_DAY_1, False, 24),),
        ),
        (
            ("item_amount", "revenue"),
            ("order__status", "order__is_gift"),
            (),
            (("open", True, 12, 30), ("open", False, 11, 80), ("closed", False, None, 200), (None, False, 13, None)),
        ),
        # `EACH` with a field that has a lookup. The review of c2 is for both of its orders.
        (("reviews",), ("EACH(customer__orders.is_gift)",), (), ((True, 1), (False, 1))),
        (
            ("reviews",),
            ("EACH(customer__orders.kind)",),
            (),
            (("large gift", 1), ("closed", 1), ("no tags (EXISTS(order__tags))", 1)),
        ),
        # Order 5 has a tag without a label, which isn't popular. Order 4 has no tags.
        (("revenue",), ("EACH(order__tags.label__is_popular)",), (), ((False, 190), (True, 60), (None, 80))),
        # The same in the condition. c1 only has gift orders, and c2 has none.
        (("reviews",), ("EACH(customer__orders.status WHERE is_gift)",), (), (("open", 1), (None, 1))),
        (
            ("reviews",),
            ("EACH(customer__orders.status WHERE NOT is_gift)",),
            (),
            (("closed", 1), ("open", 1), (None, 1)),
        ),
        # Both ways to group by tags. Only the groups of `EACH` overlap.
        (
            ("gift_dimension_revenue", "revenue", "orders"),
            ("order__is_gift", _TAG),
            (),
            (
                *((True, "gift", 30, 30, 2), (True, "sale", 20, 20, 1)),
                *((False, "sale", None, 40, 1), (False, None, None, 240, 2)),
            ),
        ),
        (("revenue",), (_TAG,), (_IS_GIFT,), (("gift", 30), ("sale", 20))),
        (
            ("review_rate",),
            ("order__is_gift", _TAG),
            (),
            ((True, "gift", 1 / 2), (True, "sale", 1), (False, "sale", None), (False, None, 1 / 2)),
        ),
        (
            ("item_amount",),
            ("order__is_gift", _TAG),
            (),
            ((True, "gift", 12), (False, None, 24)),
        ),
        # The item without an order isn't a gift and has no tags. Its amount is next to the revenue of orders 4 and 5.
        (
            ("item_amount", "revenue"),
            ("order__is_gift", _TAG),
            (),
            ((True, "gift", 12, 30), (True, "sale", None, 20), (False, "sale", None, 40), (False, None, 24, 240)),
        ),
        (("item_amount",), (_TAG,), (f"NOT {_IS_GIFT}",), ((None, 24),)),
        # A filled date has no value for both.
        (
            ("daily_item_amount",),
            ("metric_time__day", "order__is_gift", _TAG),
            (_DAYS_1_AND_2,),
            ((_DAY_1, True, "gift", 12), (_DAY_1, False, None, 24), (_DAY_2, None, None, 0)),
        ),
        # Two `EACH`. The dimension that also uses the status is empty without an order.
        (
            ("item_amount",),
            ("order__is_gift", _TAG, "EACH(order__tags.weight)", "EACH(order__customer__reviews.review)"),
            (),
            (
                *((True, "gift", weight, 1, 12) for weight in (1, 3, 5)),
                (False, None, None, 2, 11),
                (False, None, None, None, 13),
            ),
        ),
        # Without metrics.
        ((), ("order__is_gift", "order__status"), (), ((True, "open"), (False, "open"), (False, "closed"))),
    ),
)
def test_results(  # noqa: D103
    engine: EhatEngine,
    it_helpers: IntegrationTestHelpers,
    metric_names: Sequence[str],
    group_by_names: Sequence[str],
    where: Sequence[str],
    expected_rows: Sequence[_Row],
) -> None:
    _check_rows(engine, it_helpers.sql_client, metric_names, where, expected_rows, group_by_names)


@pytest.mark.parametrize(
    "metric_names, group_by_names, where, expected_rows",
    (
        (("item_amount",), ("order__is_gift",), (), ((True, 31), (False, 64))),
        (("item_amount",), ("order__is_not_gift",), (), ((False, 31), (True, 64))),
        (("item_amount",), ("order__gift_or_other",), (), (("gift", 31), ("other", 64))),
        # With a field of the order in the `expr`, there's no value without an order. Order 6 has tags and no status.
        (("item_amount",), ("order__gift_or_status",), (), (("gift", 31), ("open", 34), (None, 30))),
        (("item_amount",), ("order__is_gift_or_closed",), (), ((True, 31), (False, 34), (None, 30))),
        (
            ("item_amount",),
            ("order__kind",),
            (),
            (("large gift", 12), ("no tags (EXISTS(order__tags))", 34), (None, 49)),
        ),
        # With two joins, the order or the customer can be missing.
        (("item_amount",), ("order__customer__has_gift",), (), ((True, 12), (False, 83))),
        (("revenue",), ("customer__has_gift",), (), ((True, 30), (False, 1240))),
        # A filter on the orders before the join would make the items of the gift orders look like items without an order.
        (("item_amount",), (), (_IS_GIFT,), ((31,),)),
        (("item_amount",), (), (f"NOT {_IS_GIFT}",), ((64,),)),
        (("item_amount",), (), ("{{ Dimension('order__is_gift') }} = false",), ((64,),)),
        (("item_amount",), (), ("{{ Dimension('order__is_not_gift') }}",), ((64,),)),
        (("item_amount",), (), ("NOT {{ Dimension('order__is_gift_or_closed') }}",), ((34,),)),
        (("item_amount",), (), (f"NOT {_IS_GIFT} OR {{{{ Entity('item') }}}} = 1",), ((69,),)),
        (("item_amount",), ("order__status",), (f"NOT {_IS_GIFT}",), (("open", 34), (None, 30))),
        (("item_amount",), (), ("NOT {{ Dimension('customer__has_gift', entity_path=['order']) }}",), ((83,),)),
        (("item_amount", "revenue"), ("order__is_gift",), (f"NOT {_IS_GIFT}",), ((False, 64, 920),)),
        # Used in an `EXISTS`.
        (("item_amount",), (), ("NOT EXISTS(order__customer__orders WHERE is_gift)",), ((83,),)),
        # Without metrics, a row can be missing on both sides of a join. Order 6 is a gift without a customer.
        (
            (),
            ("order__is_gift", "customer__region"),
            (),
            ((True, "east"), (True, None), (False, "west"), (False, "north"), (False, None)),
        ),
        ((), ("customer__region",), (f"NOT {_IS_GIFT}",), (("west",), ("north",), (None,))),
        # With the ID of customer c9, who has no order.
        (
            (),
            ("customer", "customer__region", "order__is_gift"),
            ("{{ Dimension('customer__region') }} = 'north'",),
            (("c9", "north", False),),
        ),
        (
            (),
            ("item", "order__is_gift"),
            ("{{ Entity('item') }} > 3",),
            ((4, False), (5, False), (6, True), (7, False)),
        ),
        # Customer c9 has no order, but is a row with a value. Order 6 has no customer, and the customer of order 7 is missing.
        (
            (),
            ("order", "customer__region", "customer__has_review"),
            (),
            (
                *((1, "east", True), (2, "east", True), (3, "west", True), (4, "west", True), (5, "west", False)),
                *((6, None, False), (7, None, False), (None, "north", True)),
            ),
        ),
        # The same for an event without a customer. The regions `west` and `north` have no events.
        (
            (),
            ("event__is_known_or_in_store", "customer__region"),
            (),
            ((True, "east"), (True, None), (None, "west"), (None, "north")),
        ),
        (
            (),
            ("event__is_new", "customer__region"),
            (),
            ((False, "east"), (True, None), (True, "west"), (True, "north")),
        ),
    ),
)
def test_missing_rows(  # noqa: D103
    engine_with_missing_rows: EhatEngine,
    it_helpers: IntegrationTestHelpers,
    metric_names: Sequence[str],
    group_by_names: Sequence[str],
    where: Sequence[str],
    expected_rows: Sequence[_Row],
) -> None:
    _check_rows(engine_with_missing_rows, it_helpers.sql_client, metric_names, where, expected_rows, group_by_names)


def _create_engine_with_order_dimension(it_helpers: IntegrationTestHelpers, expr: str) -> EhatEngine:
    """Adds `order__tested` with those of two lookups that the `expr` uses."""
    lookups = (_HAS_GIFT_TAG, "{name: has_note, exists: order__order_notes}")
    used_lookups = (lookup for lookup in lookups if re.findall(r"\w+", lookup)[1] in expr)
    other_dimension = "    - {name: is_order_1_or_2,"
    # `$$` stands for `$` in the manifest, which is a template.
    yaml_expr = json.dumps(expr.replace("$", "$$"))
    dimension = f"    - {{name: tested, type: categorical, lookups: [{', '.join(used_lookups)}], expr: {yaml_expr}}}\n"
    return _create_engine(
        it_helpers, _MANIFEST_WITH_DIMENSIONS_YAML.replace(other_dimension, dimension + other_dimension)
    )


@pytest.mark.parametrize(
    "expr, expected_rows",
    (
        # Only depends on `exists`, so the 30 from items without an order have a value.
        ("has_gift_tag AND NOT has_note", ((True, 19), (False, 76))),
        ("CASE WHEN (has_gift_tag) = TRUE THEN 1.5 ELSE 0 END", ((1.5, 31), (0, 64))),
        ("CASE WHEN has_gift_tag THEN .5 ELSE -1 END", ((0.5, 31), (-1, 64))),
        ("2 - CASE WHEN has_gift_tag THEN 0.5 ELSE 0 END", ((1.5, 31), (2, 64))),
        (
            "CASE WHEN has_gift_tag THEN 'gift' ELSE CASE WHEN 1 < 2 THEN 'it''s' ELSE '' END END",
            (("gift", 31), ("it's", 64)),
        ),
        ("has_gift_tag -- not the status\n", ((True, 31), (False, 64))),
        ("has_gift_tag /* not the status */ OR FALSE", ((True, 31), (False, 64))),
        # NULL for a gift order, which isn't a missing order. So there's no value for a missing one either.
        ("CASE WHEN NOT has_gift_tag THEN 'other' END", (("other", 34), (None, 61))),
        ("CASE WHEN has_gift_tag THEN NULL ELSE 'other' END", (("other", 34), (None, 61))),
        # Has something else. None of these is an error.
        ("CASE WHEN has_gift_tag THEN 'gift' ELSE \"status\" END", (("gift", 31), ("open", 34), (None, 30))),
        ("CASE WHEN has_gift_tag THEN 'gift' ELSE upper('other') END", (("gift", 31), ("OTHER", 34), (None, 30))),
        ("CASE WHEN has_gift_tag THEN 'gift' ELSE $$other$$ END", (("gift", 31), ("other", 34), (None, 30))),
        ("has_gift_tag OR date_diff('day', ordered_at, ordered_at) > 0", ((True, 31), (False, 34), (None, 30))),
        ("has_gift_tag OR (SELECT FALSE)", ((True, 31), (False, 34), (None, 30))),
    ),
)
def test_value_without_order(
    engine_with_missing_rows: EhatEngine, it_helpers: IntegrationTestHelpers, expr: str, expected_rows: Sequence[_Row]
) -> None:
    """An `expr` that only depends on `exists` lookups has a value for an item without an order."""
    engine = _create_engine_with_order_dimension(it_helpers, expr)
    _check_rows(engine, it_helpers.sql_client, ("item_amount",), (), expected_rows, ("order__tested",))


@pytest.mark.parametrize(
    "expr",
    (
        # In BigQuery, this comment ends at the first `*/`.
        "has_gift_tag /* a /* b */",
        # Some warehouses can have a column with this name.
        "has_gift_tag OR end < 3",
    ),
)
def test_sql_of_other_warehouses(engine: EhatEngine, it_helpers: IntegrationTestHelpers, expr: str) -> None:
    """DuckDB can't run these, and ehat leaves them as they are."""
    sql = (
        _create_engine_with_order_dimension(it_helpers, expr)
        .explain(EhatQueryRequest.create(metric_names=("item_amount",), group_by_names=("order__tested",)))
        .sql_statement.sql
    )
    if expr.removeprefix("has_gift_tag") not in sql or "COALESCE" in sql:
        pytest.fail(f"Expected the `expr` without a value for a missing order in\n{sql}")


@pytest.mark.parametrize(
    "metric_names",
    (
        ("daily_orders",),
        ("previous_daily_orders",),
        ("revenue_change",),
        ("review_rate",),
        ("previous_daily_orders", "gift_revenue"),
    ),
    ids=lambda metric_names: "_and_".join(metric_names),
)
@pytest.mark.parametrize(
    "where",
    (
        "$is_gift",
        "NOT $is_gift",
        "$is_gift OR {{ TimeDimension('metric_time', 'day') }} = '2020-01-03'",
        "$is_gift OR EXISTS(order__tags WHERE weight = 1) OR {{ TimeDimension('metric_time', 'day') }} = '2020-01-03'",
    ),
    ids=("gift", "no_gift", "gift_or_day_3", "gift_or_exists_or_day_3"),
)
@pytest.mark.parametrize("is_grouped", (True, False))
def test_same_as_dimension_without_lookup(
    engine: EhatEngine, it_helpers: IntegrationTestHelpers, metric_names: Sequence[str], where: str, is_grouped: bool
) -> None:
    """The result has to be the same as for a dimension that lists the orders, also for dates without orders."""
    lookup_where = (where.replace("$is_gift", _IS_GIFT), _UNTIL_DAY_4)
    lookup_group_by_names = ("metric_time__day", *(("order__is_gift",) if is_grouped else ()))
    try:
        expected = engine.query(
            EhatQueryRequest.create(
                metric_names=metric_names,
                group_by_names=("metric_time__day", *(("order__is_order_1_or_2",) if is_grouped else ())),
                where_constraints=(where.replace("$is_gift", _IS_ORDER_1_OR_2), _UNTIL_DAY_4),
            )
        ).result_df
    except UnableToSatisfyQueryError:
        # A date and a field that isn't in the group-by can't be in one filter for a metric that fills missing dates.
        with pytest.raises(UnableToSatisfyQueryError):
            engine.explain(
                EhatQueryRequest.create(
                    metric_names=metric_names, group_by_names=lookup_group_by_names, where_constraints=lookup_where
                )
            )
        return
    if expected is None or len(expected.rows) == 0:
        pytest.fail("There are no rows to compare")
    _check_rows(engine, it_helpers.sql_client, metric_names, lookup_where, expected.rows, lookup_group_by_names)


def test_tags_are_only_read_for_queries_that_need_them(engine: EhatEngine) -> None:
    """Otherwise, each query for orders would read all the tags. Without optimizers, the join stays."""
    for metric_name, group_by_name, level, expected_count, other_join_count in (
        ("revenue", "order__status", SqlOptimizationLevel.O5, 0, 0),
        ("revenue", "order__status", SqlOptimizationLevel.O2, 0, 0),
        ("revenue", "order__is_gift", SqlOptimizationLevel.O5, 1, 0),
        # Two different conditions, and one without.
        ("revenue", "order__kind", SqlOptimizationLevel.O5, 3, 0),
        ("revenue", "order__is_gift", SqlOptimizationLevel.O2, 1, 0),
        # With a join from the items to the orders.
        ("item_amount", "order__status", SqlOptimizationLevel.O5, 0, 1),
        ("item_amount", "order__is_gift", SqlOptimizationLevel.O5, 1, 1),
        ("item_amount", "order__kind", SqlOptimizationLevel.O5, 3, 1),
    ):
        sql = engine.explain(
            EhatQueryRequest.create(
                metric_names=(metric_name,), group_by_names=(group_by_name,), sql_optimization_level=level
            )
        ).sql_statement.sql
        if (
            sql.count(".fo_order_tags") != expected_count
            # The second join is the one with the value.
            or sql.count("JOIN") != 2 * expected_count + other_join_count
            or "sold_at__" in sql
        ):
            pytest.fail(f"Expected to read the tags {expected_count} times for {group_by_name} with {level} in\n{sql}")


@pytest.mark.parametrize(
    "old, new, message",
    (
        ("is_gift, exists: order__tags,", "is_gift, exists: tags,", "needs the entity(.|\n)*`order__tags`"),
        (
            "is_gift, exists: order__tags,",
            "is_gift, exists: order__tag,",
            "Lookup `is_gift` of dimension `is_gift` in semantic model `orders`(.|\n)*no `order__tag`(.|\n)*"
            "`order__tags`, `order__order_",
        ),
        ("\"tag_name = 'gift'\"", "status = 1", "fields(.|\n)*tag_name"),
        (
            "{name: has_review, exists: customer__reviews}",
            "{name: has_review, exists: order__customer__reviews}",
            "has to start with an entity(.|\n)*`customer`",
        ),
        (
            "{name: has_review, exists: customer__reviews}",
            "{name: has_review, exists: review__review_votes}",
            "of semantic model `orders`: `order`, `customer`",
        ),
        (
            "\"tagged_at >= '2020-03-01'\"",
            "order__has_popular_label",
            "use each other(.|\n)*`orders.has_popular_label` -> `labels.is_popular` -> `orders.has_popular_label`",
        ),
        ("customer__orders, where: is_gift", "customer__orders, where: customer_has_gift", "use each other"),
    ),
)
def test_invalid_definitions(it_helpers: IntegrationTestHelpers, old: str, new: str, message: str) -> None:
    """These are found when the engine is created, and not with the first query that uses the dimension."""
    manifest_yaml = _MANIFEST_WITH_DIMENSIONS_YAML.replace(old, new)
    if manifest_yaml == _MANIFEST_WITH_DIMENSIONS_YAML:
        pytest.fail(f"{old} isn't in the manifest")
    with pytest.raises(SemanticManifestConfigurationError, match=message):
        _create_engine(it_helpers, manifest_yaml)


@pytest.mark.parametrize(
    "metric_names, group_by_names, where, expected_models",
    (
        (("revenue",), ("order__is_gift",), (), {"orders", "order_tags"}),
        (("revenue",), (), (_IS_GIFT,), {"orders", "order_tags"}),
        (("revenue",), ("order__has_popular_label",), (), {"orders", "order_tags", "labels"}),
        (("revenue",), ("customer__has_gift",), (), {"orders", "order_tags", "customers"}),
        (("revenue",), (), ("EXISTS(customer__orders WHERE is_gift)",), {"orders", "order_tags"}),
        (("gift_dimension_revenue",), (), (), {"orders", "order_tags"}),
        (("reviews",), ("EACH(customer__orders.is_gift)",), (), {"reviews", "orders", "order_tags"}),
        (("reviews",), ("EACH(customer__orders.status WHERE is_gift)",), (), {"reviews", "orders", "order_tags"}),
        (("reviews",), ("EACH(customer__orders.status)",), (), {"reviews", "orders"}),
        (("revenue",), ("order__status",), (), {"orders"}),
    ),
)
def test_queried_models(
    engine: EhatEngine,
    metric_names: Sequence[str],
    group_by_names: Sequence[str],
    where: Sequence[str],
    expected_models: set[str],
) -> None:
    """The models that are read for the definition are included. The plan only has them for `EACH`."""
    query_models = engine._query_parser.parse_and_validate_query(
        metric_names=metric_names, group_by_names=group_by_names, where_constraint_strs=where
    ).queried_semantic_models
    plan_models = engine.explain(
        EhatQueryRequest.create(metric_names=metric_names, group_by_names=group_by_names, where_constraints=where)
    ).dataflow_plan.source_semantic_models
    has_each = any(name.startswith("EACH(") for name in group_by_names)
    for models in (query_models, plan_models) if has_each else (query_models,):
        if {model.semantic_model_name for model in models} != expected_models:
            pytest.fail(f"Expected {expected_models}, got {models}")


def test_listed_dimension(engine: EhatEngine) -> None:
    """It's listed like other dimensions, with the `expr` as it's written and the lookups."""
    dimensions = {
        dimension.dunder_name: (dimension.expr, tuple((x.name, x.exists, x.where) for x in dimension.lookups))
        for dimension in engine.list_dimensions(["revenue"])
    }
    for name, expected in (
        ("order__is_gift", (None, (("is_gift", "order__tags", "tag_name = 'gift'"),))),
        ("order__is_not_gift", ("NOT has_gift_tag", (("has_gift_tag", "order__tags", "tag_name = 'gift'"),))),
        ("order__is_order_1_or_2", ("order_id IN (1, 2)", ())),
    ):
        if dimensions.get(name) != expected:
            pytest.fail(f"Expected {expected} for {name} in {dimensions}")
    values = engine.get_dimension_values(metric_names=["revenue"], get_group_by_values="order__is_gift")
    if sorted(values) != ["False", "True"]:
        pytest.fail(f"Unexpected values: {values}")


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
    """The names that are SQL words have quotes, and the `expr` is the lookup. Only DuckDB can run here."""
    sql_plan = engine.explain(
        EhatQueryRequest.create(
            metric_names=("revenue",), group_by_names=("order__has_public_note",), sql_optimization_level=level
        )
    ).convert_to_sql_plan_result.sql_plan
    sql = renderer.render_sql_plan(sql_plan).sql
    if re.search(r"([`\"])type\1 = 'public'", sql, re.IGNORECASE) is None:
        pytest.fail(f"Expected a quoted name in the condition in\n{sql}")
    for pattern in (
        r"\.order_id = (\w+)\.ehat__lookup_key\s+INNER JOIN",
        r"(\w+)\.has_public_note AS order__has_public_note\b(.|\n)*"
        r"\s\1\.has_public_note = \(\w+\.ehat__lookup_key IS NOT NULL\)",
    ):
        if re.search(pattern, sql) is None:
            pytest.fail(f"Expected {pattern} in\n{sql}")


def test_model_that_links_to_itself(
    engine_with_roles: EhatEngine, sql_client: SqlClient, ehat_test_configuration: EhatTestConfiguration  # noqa: F811
) -> None:
    """User 1 has a balance of 10 and invited the users 2 and 3, with a balance of 60."""
    dimensions = {
        "has_invited": ("exists: user__invited_users", {(True, 10), (False, 60)}),
        "inviter_has_red_note": ("exists: inviter__notes, where: \"color = 'red'\"", {(True, 60), (False, 10)}),
        # Nobody was invited by someone that was invited. The field is from the invited user, and then from the inviter.
        "has_invited_inviter": ("exists: user__invited_users, where: has_invited", {(False, 70)}),
        # User 2 bought from user 1, who has invited users. User 3 bought from user 2, who hasn't.
        "bought_from_inviter": ("exists: user__purchases, where: seller__has_invited", {(True, 20), (False, 50)}),
    }
    first_dimension = "    - {name: balance_group,"
    engine = create_engine_with_roles(
        ROLES_YAML.replace(
            first_dimension,
            "".join(
                f"    - {{name: {name}, type: categorical, lookups: [{{name: {name}, {lookup}}}]}}\n"
                for name, (lookup, _) in dimensions.items()
            )
            + first_dimension,
        ),
        sql_client,
        ehat_test_configuration.ehat_source_schema,
    )
    for name, (_, expected_rows) in dimensions.items():
        for level in (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5):
            result = engine.query(
                EhatQueryRequest.create(
                    metric_names=("balance",), group_by_names=(f"user__{name}",), sql_optimization_level=level
                )
            ).result_df
            if result is None or set(result.rows) != expected_rows:
                pytest.fail(f"Expected {expected_rows} for {name} with {level}, got {result}")
