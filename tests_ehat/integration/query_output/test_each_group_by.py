"""Tests `EACH(order__tags.tag_name)` in a group-by. An order counts once under each of its tags.

Uses the tables of `test_exists_filters`, and the items of the orders. Balls and dolls are toys, and pens are for the office:

    order  items
    1      ball, doll
    2      ball, pen
    3      pen
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Mapping, Sequence
from string import Template
from typing import Optional, Tuple

import pytest

from ehat.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from ehat.sql.render.postgres import PostgresSQLSqlPlanRenderer
from tests_ehat.integration.conftest import IntegrationTestHelpers
from tests_ehat.integration.query_output.test_exists_filters import (
    _DAY_1,
    _DAY_3,
    _IS_GIFT,
    _IS_OPEN,
    _MANIFEST_YAML,
    _check_rows,
    _create_engine,
    _sorted_rows,
)
from tests_ehat.integration.query_output.test_exists_filters import engine as exists_filters_engine  # noqa: F401

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.duckdb_only

_Row = Tuple[object, ...]

_TAG = "EACH(order__tags.tag_name)"
_HEAVY_TAG = "EACH(order__tags.tag_name WHERE weight > 2)"
_CATEGORY = "EACH(order__items.product__category)"

_MORE_TABLES_SQL = """
CREATE TABLE $schema.fo_items AS SELECT * FROM (VALUES
    (1, 1, 'ball'), (2, 1, 'doll'), (3, 2, 'ball'), (4, 2, 'pen'), (5, 3, 'pen')
) AS t (item_id, order_id, product_id);
CREATE TABLE $schema.fo_products AS SELECT * FROM (VALUES
    ('ball', 'toys'), ('doll', 'toys'), ('pen', 'office')
) AS t (product_id, category);
CREATE TABLE $schema.fo_tag_views AS SELECT * FROM (VALUES (1, 1), (2, 1), (3, 6)) AS t (view_id, tag_id);
"""

_MORE_MODELS_YAML = """
---
semantic_model:
  name: items
  node_relation: {schema_name: $schema, alias: fo_items}
  entities:
    - {name: item, type: primary, expr: item_id}
    - {name: order, type: foreign, expr: order_id}
    - {name: product, type: foreign, expr: product_id}
---
semantic_model:
  name: products
  node_relation: {schema_name: $schema, alias: fo_products}
  entities:
    - {name: product, type: primary, expr: product_id}
  dimensions:
    - {name: category, type: categorical}
---
semantic_model:
  name: tag_views
  node_relation: {schema_name: $schema, alias: fo_tag_views}
  defaults: {agg_time_dimension: viewed_at}
  primary_entity: tag_view
  entities:
    - {name: tag, type: foreign, expr: tag_id}
  measures:
    - {name: views, expr: "1", agg: sum, create_metric: true}
  dimensions:
    - {name: viewed_at, type: time, expr: "TIMESTAMP '2020-01-01'", type_params: {time_granularity: day}}
"""

# The orders in each group, as normal dimensions of the orders. Grouping by a tag has to be the same as filtering by these.
_ORDERS_IN_GROUP: Mapping[str, Mapping[Optional[str], str]] = {
    _TAG: {
        "gift": "order_id IN (SELECT t.order_id FROM $schema.fo_order_tags t WHERE t.tag_name = 'gift')",
        "sale": "order_id IN (SELECT t.order_id FROM $schema.fo_order_tags t WHERE t.tag_name = 'sale')",
        None: "order_id NOT IN (1, 2, 3)",
    },
    _HEAVY_TAG: {
        "gift": "order_id IN (SELECT t.order_id FROM $schema.fo_order_tags t WHERE t.tag_name = 'gift' AND t.weight > 2)",
        "sale": "order_id IN (SELECT t.order_id FROM $schema.fo_order_tags t WHERE t.tag_name = 'sale' AND t.weight > 2)",
        None: "order_id NOT IN (1, 2)",
    },
    _CATEGORY: {"toys": "order_id IN (1, 2)", "office": "order_id IN (2, 3)", None: "order_id IN (4, 5)"},
}


def _get_group_dimension_name(each: str, group: Optional[str]) -> str:
    return f"in_group_{tuple(_ORDERS_IN_GROUP).index(each)}_{group}".lower()


@pytest.fixture
def engine(it_helpers: IntegrationTestHelpers, exists_filters_engine: EhatEngine) -> Iterator[EhatEngine]:  # noqa: F811
    """An engine for the tables in the description of this file."""
    schema = it_helpers.source_schema
    table_names = ("items", "products", "tag_views")
    for table_name in table_names:
        it_helpers.sql_client.execute(f"DROP TABLE IF EXISTS {schema}.fo_{table_name}")
    for statement in Template(_MORE_TABLES_SQL).substitute(schema=schema).strip().split(";")[:-1]:
        it_helpers.sql_client.execute(statement)
    yield _create_engine(it_helpers, _create_manifest_yaml())
    for table_name in table_names:
        it_helpers.sql_client.execute(f"DROP TABLE {schema}.fo_{table_name}")


def _create_manifest_yaml() -> str:
    status_dimension = "    - {name: status, type: categorical}\n"
    group_dimensions = "".join(
        f'    - {{name: {_get_group_dimension_name(each, group)}, type: categorical, expr: "{expr}"}}\n'
        for each, group_to_expr in _ORDERS_IN_GROUP.items()
        for group, expr in group_to_expr.items()
    )
    return _MANIFEST_YAML.replace(status_dimension, status_dimension + group_dimensions, 1) + _MORE_MODELS_YAML


@pytest.mark.parametrize(
    "metric_names, group_by_names, where, expected_rows",
    (
        # Order 1 has 3 gift tags, and counts once. Order 2 is in both groups.
        (("revenue",), (_TAG,), (), (("gift", 30), ("sale", 60), (None, 240))),
        (("orders",), (_TAG,), (), (("gift", 2), ("sale", 2), (None, 2))),
        (("average_amount", "buyers"), (_TAG,), (), (("gift", 15, 1), ("sale", 30, 2), (None, 120, 2))),
        (("revenue",), ("each ( ORDER__TAGS . Tag_Name )",), (), (("gift", 30), ("sale", 60), (None, 240))),
        (
            ("revenue",),
            (_TAG, "order__status"),
            (),
            (
                *(("gift", "open", 30), ("sale", "open", 20), ("sale", "closed", 40)),
                *((None, "open", 80), (None, "closed", 160)),
            ),
        ),
        # The entity that has the tags can be in the group-by too.
        (("orders",), ("order", _TAG), (_IS_GIFT,), ((1, "gift", 1), (2, "gift", 1), (2, "sale", 1))),
        # A filter selects the orders, and not their tags.
        (("revenue",), (_TAG,), (_IS_GIFT,), (("gift", 30), ("sale", 20))),
        (("revenue",), (_TAG,), ("NOT EXISTS(order__tags)",), ((None, 80),)),
        (("revenue",), (_TAG,), ("EXISTS(order__tags WHERE tag_name IS NOT NULL)",), (("gift", 30), ("sale", 60))),
        (("revenue",), (_TAG,), (f"{_IS_GIFT} OR {_IS_OPEN}",), (("gift", 30), ("sale", 20), (None, 80))),
        (("revenue",), (_TAG,), ("{{ Metric('tag_count', ['order']) }} >= 3",), (("gift", 10),)),
        # Heavy tags. Order 2 has a light gift tag, and order 3 a light sale tag.
        (("revenue",), (_HEAVY_TAG,), (), (("gift", 10), ("sale", 20), (None, 280))),
        (
            ("revenue",),
            ("EACH(order__tags.tag_name WHERE weight = 1 OR weight = 5)",),
            (),
            (("gift", 30), ("sale", 60), (None, 240)),
        ),
        (("revenue",), ("EACH(order__tags.tag_name WHERE label__status = 'old')",), (), (("sale", 60), (None, 250))),
        (("orders",), ("EACH(order__tags.tag_name WHERE weight = 99)",), (), ((None, 5),)),
        # One link further. Order 1 has two toys.
        (("revenue",), (_CATEGORY,), (), (("toys", 30), ("office", 60), (None, 240))),
        (
            ("revenue",),
            ("EACH(order__items.product__category WHERE product = 'doll')",),
            (),
            (("toys", 10), (None, 300)),
        ),
        # An entity, a number, a true or false value, and a name that is a SQL word.
        (("revenue",), ("EACH(order__tags.label)",), (), (("gift", 30), ("sale", 60), (None, 240))),
        (("orders",), ("EACH(order__tags.weight)",), (), ((1, 4), (3, 1), (5, 2), (None, 1))),
        (("orders",), ("EACH(order__tags.is_heavy)",), (), ((False, 4), (True, 2), (None, 1))),
        (("revenue",), ("EACH(order__order_notes.type)",), (), (("internal", 90), ("public", 80), (None, 220))),
        (("revenue",), ("EACH(order__order_notes.type WHERE type <> 'public')",), (), (("internal", 90), (None, 220))),
        # Through another entity. Customer c1 has up votes and c2 a down vote, for their reviews.
        (("revenue",), ("EACH(customer__reviews.review)",), (), ((1, 30), (2, 120), (None, 160))),
        (("tag_count",), ("EACH(order__customer__reviews.review)",), (), ((1, 5), (2, 1), (None, 2))),
        (("tag_count",), ("EACH(order__order_notes.author)",), (), (("a", 3), (None, 5))),
        # Metrics with different filters, and metrics from metrics.
        (
            ("gift_revenue", "sale_revenue", "revenue"),
            (_TAG,),
            (),
            (("gift", 30, 20, 30), ("sale", 20, 60, 60), (None, None, None, 240)),
        ),
        (("gift_share",), (_TAG,), (), (("gift", 1), ("sale", 1 / 2), (None, None))),
        (("revenue_per_order",), (_TAG,), (), (("gift", 15), ("sale", 30), (None, 120))),
        # The latest day is chosen from all orders. Orders 4 and 5 are from that day.
        (("latest_revenue",), (_TAG,), (), ((None, 240),)),
        (("revenue_to_date",), (_TAG,), (), (("gift", 30), ("sale", 60), (None, 240))),
        # The review of c1 follows order 2, and the one of c2 follows order 4.
        (("review_rate",), (_TAG,), (), (("gift", 1 / 2), ("sale", 1 / 2), (None, 1 / 2))),
    ),
)
def test_result(  # noqa: D103
    engine: EhatEngine,
    it_helpers: IntegrationTestHelpers,
    metric_names: Sequence[str],
    group_by_names: Sequence[str],
    where: Sequence[str],
    expected_rows: Sequence[_Row],
) -> None:
    _check_rows(engine, it_helpers.sql_client, metric_names, where, expected_rows, group_by_names)


_METRIC_NAMES = (
    *("revenue", "orders", "average_amount", "gift_revenue", "gift_share", "revenue_per_order", "latest_revenue"),
    *("revenue_change", "revenue_to_date", "revenue_last_2_days", "daily_orders", "previous_daily_orders"),
    *("review_rate", "sale_review_rate"),
)
_METRIC_NAMES_THAT_NEED_A_DATE = {"revenue_change", "revenue_last_2_days", "previous_daily_orders"}
_IS_DAY_3 = "{{ TimeDimension('metric_time', 'day') }} = '2020-01-03'"


def _get_rows_with_values(
    column_names: Sequence[str], rows: Sequence[_Row], metric_names: Sequence[str], group: Mapping[str, object]
) -> Sequence[str]:
    """Return comparable rows, without those that are 0 or NULL for all metrics.

    As in other group-bys, a date without orders is 0 in the row with NULL. It has no row for the other groups.
    """
    rows_with_values = []
    for row in _sorted_rows(rows):
        name_to_value = {**dict(zip(column_names, row, strict=True)), **group}
        values = tuple(round(float(str(name_to_value.pop(name) or 0)), 9) for name in metric_names)
        if any(values):
            rows_with_values.append(str((sorted(name_to_value.items()), values)))
    return sorted(rows_with_values)


def check_same_as_filter_on_the_group(
    engine: EhatEngine,
    it_helpers: IntegrationTestHelpers,
    metric_names: Sequence[str],
    each: str,
    group_by_names: Sequence[str],
    where: Sequence[str],
) -> int:
    """Check each row against a query without `EACH` that's filtered by the orders in the group.

    Returns the number of rows.
    """
    expected_rows: list[str] = []
    each_column_name = ""
    actual: list[Tuple[str, Sequence[str], Sequence[_Row]]] = []
    for level, optimizations in (
        (SqlOptimizationLevel.O0, frozenset[DataflowPlanOptimization]()),
        (SqlOptimizationLevel.O5, frozenset((DataflowPlanOptimization.SOURCE_SCAN,))),
        (SqlOptimizationLevel.O5, DataflowPlanOptimization.all_optimizations()),
    ):
        result = engine.explain(
            EhatQueryRequest.create(
                metric_names=metric_names,
                group_by_names=(*group_by_names, each),
                where_constraints=where,
                time_constraint_start=_DAY_1,
                time_constraint_end=_DAY_3,
                sql_optimization_level=level,
                dataflow_plan_optimizations=optimizations,
            )
        )
        each_column_name = result.overlapping_group_by or ""
        sql_plan = result.convert_to_sql_plan_result.sql_plan
        for sql in (result.sql_statement.sql, PostgresSQLSqlPlanRenderer().render_sql_plan(sql_plan).sql):
            data_table = it_helpers.sql_client.query(sql)
            actual.append((sql, data_table.column_names, data_table.rows))

    for group in _ORDERS_IN_GROUP[each]:
        in_group = f"{{{{ Dimension('order__{_get_group_dimension_name(each, group)}') }}}}"
        expected = engine.query(
            EhatQueryRequest.create(
                metric_names=metric_names,
                group_by_names=group_by_names,
                where_constraints=(*where, in_group),
                time_constraint_start=_DAY_1,
                time_constraint_end=_DAY_3,
            )
        ).result_df
        assert expected is not None
        expected_rows.extend(
            _get_rows_with_values(expected.column_names, expected.rows, metric_names, {each_column_name: group})
        )
    for sql, column_names, rows in actual:
        actual_rows = _get_rows_with_values(column_names, rows, metric_names, {})
        if actual_rows != sorted(expected_rows):
            pytest.fail(f"Expected {sorted(expected_rows)}, got {actual_rows} from\n{sql}")
    return len(expected_rows)


@pytest.mark.parametrize(
    "metric_names", tuple(zip(_METRIC_NAMES, (*_METRIC_NAMES[1:], _METRIC_NAMES[0]), strict=True)), ids="-".join
)
def test_same_as_filter_on_the_group(
    engine: EhatEngine, it_helpers: IntegrationTestHelpers, metric_names: Sequence[str]
) -> None:
    """Metrics are queried in pairs, as optimizers combine them. The filter has tags, a field and a date in one `OR`."""
    for group_by_names in ((), ("metric_time__day",), ("metric_time__day", "order", "order__status")):
        if len(group_by_names) == 0 and not _METRIC_NAMES_THAT_NEED_A_DATE.isdisjoint(metric_names):
            continue
        # With this filter, the metric needs the fields in the group-by, as it adds dates that have no order.
        if len(group_by_names) == 1 and "daily_orders" in metric_names:
            continue
        row_count = check_same_as_filter_on_the_group(
            engine, it_helpers, metric_names, _TAG, group_by_names, (f"{_IS_GIFT} OR {_IS_DAY_3} OR {_IS_OPEN}",)
        )
        if row_count == 0:
            pytest.fail("There are no rows to compare")
