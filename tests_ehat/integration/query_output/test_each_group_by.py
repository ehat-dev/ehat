"""Tests `EACH(order__tags.tag_name)` in a group-by. An order counts once under each of its tags.

Uses the tables of `test_exists_filters`, and the items of the orders. Balls and dolls are toys, and pens are for the office:

    order  items
    1      ball, doll
    2      ball, pen
    3      pen
"""

from __future__ import annotations

import datetime
import logging
import re
from collections.abc import Iterator, Mapping, Sequence
from string import Template
from typing import Optional, Tuple

import pytest
from ehat_semantics.errors.error_classes import InvalidQueryException

from ehat.dataflow.nodes.join_to_each import JoinToEachNode
from ehat.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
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
from tests_ehat.integration.query_output.test_exists_dimensions import fail_if_an_optimizer_fails  # noqa: F401
from tests_ehat.integration.query_output.test_exists_filters import (
    _DAY_1,
    _DAY_2,
    _DAY_3,
    _IS_GIFT,
    _IS_OPEN,
    _MANIFEST_YAML,
    _check_rows,
    _create_engine,
    _sorted_rows,
)
from tests_ehat.integration.query_output.test_exists_filters import engine as exists_filters_engine  # noqa: F401
from tests_ehat.integration.query_output.test_exists_filters_with_roles import engine as roles_engine  # noqa: F401

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.duckdb_only

_Row = Tuple[object, ...]

_TAG = "EACH(order__tags.tag_name)"
_HEAVY_TAG = "EACH(order__tags.tag_name WHERE weight > 2)"
_CATEGORY = "EACH(order__items.product__category)"

_MORE_TABLES_SQL = """
CREATE TABLE $schema.fo_items AS SELECT * FROM (VALUES
    (1, 1, 'ball'), (2, 1, 'doll'), (3, 2, 'ball'), (4, 2, 'pen'), (5, 3, 'pen'), (6, 1, 'box')
) AS t (item_id, order_id, product_id);
CREATE TABLE $schema.fo_products AS SELECT * FROM (VALUES
    ('ball', 'toys'), ('doll', 'toys'), ('pen', 'office'), ('box', NULL)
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
---
metric:
  name: average_to_date
  type: cumulative
  type_params: {measure: average_amount}
---
metric:
  name: median_to_date
  type: cumulative
  type_params: {measure: median_amount}
---
metric:
  name: buyers_to_date
  type: cumulative
  type_params: {measure: buyers}
---
metric:
  name: counted_customers_to_date
  type: cumulative
  type_params: {measure: counted_customers}
---
saved_query:
  name: revenue_by_tag
  query_params:
    metrics: [revenue]
    group_by: ["EACH(order__tags.tag_name WHERE weight > 2)"]
    order_by: ["-EACH(order__tags.tag_name WHERE weight > 2)"]
    where: ["EXISTS(order__tags WHERE tag_name IS NOT NULL)"]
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
    # Counts can be written as `COUNT(x)`. Tag 7 has no name.
    orders_measure = '    - {name: orders, expr: "1", agg: sum, create_metric: true}\n'
    more_orders_measures = (
        "    - {name: counted_customers, expr: customer_id, agg: count, create_metric: true}\n"
        "    - {name: median_amount, expr: amount, agg: median, create_metric: true}\n"
    )
    tags_measure = '    - {name: tag_count, expr: "1", agg: sum, create_metric: true}\n'
    more_tags_measures = "    - {name: counted_names, expr: tag_name, agg: count, create_metric: true}\n"
    return (
        _MANIFEST_YAML.replace(status_dimension, status_dimension + group_dimensions, 1)
        .replace(orders_measure, orders_measure + more_orders_measures, 1)
        .replace(tags_measure, tags_measure + more_tags_measures, 1)
        + _MORE_MODELS_YAML
    )


@pytest.mark.parametrize(
    "metric_names, group_by_names, where, expected_rows",
    (
        # Order 1 has 3 gift tags, and counts once. Order 2 is in both groups.
        (("revenue",), (_TAG,), (), (("gift", 30), ("sale", 60), (None, 240))),
        (("orders",), (_TAG,), (), (("gift", 2), ("sale", 2), (None, 2))),
        (("counted_customers", "median_amount"), (_TAG,), (), (("gift", 2, 15), ("sale", 2, 30), (None, 2, 120))),
        (("counted_customers",), (_TAG,), (_IS_OPEN,), (("gift", 2), ("sale", 1), (None, 1))),
        # Running totals up to the last day.
        (
            ("revenue_to_date", "average_to_date", "median_to_date", "buyers_to_date", "counted_customers_to_date"),
            (_TAG,),
            (),
            (("gift", 30, 15, 15, 1, 2), ("sale", 60, 30, 30, 2, 2), (None, 240, 120, 120, 2, 2)),
        ),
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
        # One link further. Order 1 has two toys, and a box without a category. NULL is only for orders that have none.
        (("revenue",), (_CATEGORY,), (), (("toys", 30), ("office", 60), (None, 240))),
        (
            ("revenue",),
            ("EACH(order__items.product__category WHERE product = 'doll')",),
            (),
            (("toys", 10), (None, 300)),
        ),
        (
            ("revenue",),
            ("EACH(order__items.product__category WHERE product = 'box' OR product = 'doll')",),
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
        (
            ("tag_count", "counted_names"),
            ("EACH(order__order_notes.author)",),
            (),
            (("a", 3, 3), (None, 5, 4)),
        ),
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
    *("counted_customers", "median_amount"),
    *("average_to_date", "median_to_date", "buyers_to_date", "counted_customers_to_date"),
)
_METRIC_NAMES_THAT_NEED_A_DATE = {"revenue_change", "revenue_last_2_days", "previous_daily_orders"}
_RENDERERS = (
    BigQuerySqlPlanRenderer(),
    ClickHouseSqlPlanRenderer(),
    DatabricksSqlPlanRenderer(),
    DuckDbSqlPlanRenderer(),
    PostgresSQLSqlPlanRenderer(),
    RedshiftSqlPlanRenderer(),
    SnowflakeSqlPlanRenderer(),
)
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
                sql_optimization_level=SqlOptimizationLevel.O0,
                dataflow_plan_optimizations=frozenset(),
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


@pytest.mark.parametrize(
    "metric_name, each, expected_rows",
    (
        # User 1 invited user 2, who has a low balance, and user 3.
        ("balance", "EACH(user__invited_users.balance_group)", (("low", 10), ("high", 10), (None, 60))),
        ("balance", "EACH(inviter__notes.color)", (("red", 60), (None, 10))),
        ("balance", "EACH(user__sales.buyer)", ((2, 10), (3, 20), (None, 40))),
        ("balance", "EACH(user__sales.buyer__balance_group)", (("low", 10), ("high", 20), (None, 40))),
        ("sale_count", "EACH(buyer__sales.item)", (("lamp", 1), (None, 1))),
        ("sale_count", "EACH(buyer__inviter__notes.color)", (("red", 2),)),
    ),
)
def test_roles(
    roles_engine: EhatEngine,  # noqa: F811
    it_helpers: IntegrationTestHelpers,
    metric_name: str,
    each: str,
    expected_rows: Sequence[_Row],
) -> None:
    """Uses the tables of `test_exists_filters_with_roles`."""
    _check_rows(roles_engine, it_helpers.sql_client, (metric_name,), (), expected_rows, (each,))


@pytest.mark.parametrize(
    "metric_name, each, name",
    (
        # A user is one of the users that the inviter invited.
        ("balance", "EACH(inviter__invited_users.balance_group)", "user__balance_group"),
        ("sale_count", "EACH(buyer__purchases.item)", "sale__item"),
    ),
)
def test_roles_with_one_row(
    roles_engine: EhatEngine,  # noqa: F811
    metric_name: str,
    each: str,
    name: str,
) -> None:
    """The name of the normal group-by is in the error."""
    with pytest.raises(InvalidQueryException, match=f"already has one of(.|\n)*`{name}`, in a separate query"):
        roles_engine.explain(EhatQueryRequest.create(metric_names=(metric_name,), group_by_names=(each,)))


def test_filled_dates(engine: EhatEngine, it_helpers: IntegrationTestHelpers) -> None:
    """As in other group-bys, a date without orders is 0 in the row with NULL, and the other groups have no row for it."""
    day_4 = datetime.datetime(2020, 1, 4)
    _check_rows(
        engine,
        it_helpers.sql_client,
        ("daily_orders",),
        (),
        (
            *((_DAY_1, "gift", 1), (_DAY_2, "gift", 1), (_DAY_2, "sale", 2)),
            *((_DAY_3, None, 2), (day_4, None, 0)),
        ),
        ("metric_time__day", _TAG),
        last_day=day_4,
    )


@pytest.mark.parametrize(
    "each, order_by_names, limit, expected_rows",
    (
        (_TAG, (f"-{_TAG}",), None, (("sale", 60), ("gift", 30), (None, 240))),
        (_TAG, ("-revenue",), 2, ((None, 240), ("sale", 60))),
        # The condition is optional, as there's one `EACH`.
        (_HEAVY_TAG, (f"-{_TAG}",), 1, (("sale", 20),)),
        (_HEAVY_TAG, (f"-{_HEAVY_TAG}",), 1, (("sale", 20),)),
    ),
)
def test_order_by(
    engine: EhatEngine,
    each: str,
    order_by_names: Sequence[str],
    limit: Optional[int],
    expected_rows: Sequence[_Row],
) -> None:
    """Checks the order of the rows, and the field that says that an order can be in many rows."""
    result = engine.query(
        EhatQueryRequest.create(
            metric_names=("revenue",), group_by_names=(each,), order_by_names=order_by_names, limit=limit
        )
    )
    if result.result_df is None or tuple(result.result_df.rows) != tuple(expected_rows):
        pytest.fail(f"Expected {expected_rows}, got {result.result_df}")
    if result.overlapping_group_by != "each_order__tags__tag_name":
        pytest.fail(f"Unexpected column: {result.overlapping_group_by}")


def test_result_without_overlap(engine: EhatEngine) -> None:  # noqa: D103
    result = engine.explain(EhatQueryRequest.create(metric_names=("revenue",), group_by_names=("order__status",)))
    if result.overlapping_group_by is not None:
        pytest.fail(f"Unexpected column: {result.overlapping_group_by}")


def test_saved_query(engine: EhatEngine) -> None:
    """Order 1 has a heavy gift tag, and order 2 a heavy sale tag. Order 3 only has a light one."""
    result = engine.query(EhatQueryRequest.create(saved_query_name="revenue_by_tag")).result_df
    if result is None or tuple(result.rows) != (("sale", 20), ("gift", 10), (None, 40)):
        pytest.fail(f"Unexpected result: {result}")


_ONE_FORM = "Write EACH\\(order__tags.tag_name\\)"


@pytest.mark.parametrize(
    "metric_names, group_by_names, message",
    (
        # Written like a normal field.
        (("revenue",), ("order__tag_name",), "group by:\\s+EACH\\(order__tags.tag_name\\)"),
        (("gift_share",), ("order__tags__tag_name",), "group by:\\s+EACH\\(order__tags.tag_name\\)"),
        # A date can only be used in a filter.
        (("revenue",), ("order__tagged_at__month",), "EXISTS\\(order__tags WHERE tagged_at"),
        (("revenue",), ("EACH(order__tags.tagged_at)",), "can't group by a date yet(.|\n)*: tag_name, weight"),
        (("revenue",), ("EACH(order__tags, tag_name)",), _ONE_FORM),
        (("revenue",), ("EACH(order__tags)",), _ONE_FORM),
        (("revenue",), ("EACH(order__tags.tag_name) DESC",), _ONE_FORM),
        (("revenue",), ("EACH(order__tag.tag_name)",), "There is no `order__tag`. EACH can be used with `order__tags`"),
        (("revenue",), ("EACH(tags.tag_name)",), "needs the entity"),
        (("revenue",), ("EACH(order__tags.nme)",), "`order__tags` has no `nme`(.|\n)*: tag_name, weight"),
        (("revenue",), ("EACH(order__tags.tag_name WHERE status = 'open')",), "status can't be used here"),
        (("revenue",), ("EACH(order__tags.tag_name WHERE COUNT(*) > 1)",), "can't have an aggregation"),
        (("revenue",), ("EACH(order__tags.tag_name WHERE {{ Dimension('x') }})",), "in EACH by their name"),
        (("revenue",), ("EXISTS(order__tags WHERE weight > 2)",), "In a group-by, write EACH\\(order__tags"),
        (("revenue",), (_TAG, _HEAVY_TAG), "one EACH. Use two queries"),
        (("revenue",), (_TAG, _CATEGORY), "one EACH. Use two queries"),
        # Every metric needs the order.
        (("reviews",), (_TAG,), "`reviews` has no `order`, so it can't be grouped by `order__tags`"),
        (("revenue", "reviews"), (_TAG,), "`reviews` has no `order`, so it can't be grouped by `order__tags`"),
        # A tag would count under each of the tags of its order.
        (("tag_count",), (_TAG,), "`tag_count` already has one(.|\n)* `tag__tag_name`, in a separate query"),
        (("revenue", "tag_count"), (_TAG,), "`tag_count` already has one(.|\n)* `tag__tag_name`, in a separate"),
        (
            ("tag_count",),
            ("EACH(order__tags.label)",),
            "`tag_count` already has one(.|\n)* `tag__label`, in a separate",
        ),
        (("tag_count",), ("EACH(order__tags.tag)",), "`tag_count` already has one(.|\n)* `tag`, in a separate"),
        (("tag_count",), ("EACH(order__tags.tagged_at)",), "`tag_count` already has one(.|\n)* `tag__tagged_at`, in a"),
        (("views",), ("EACH(tag__order__tags.label__status)",), "`views` already has one(.|\n)* `label__status`, in a"),
        (("views",), ("EACH(tag__order__tags.tag_name)",), "`views` already has one(.|\n)* `tag__tag_name`, in a"),
        (("revenue",), ("EACH(customer__orders.status)",), "`revenue` already has one(.|\n)* `order__status`, in a"),
        ((), (_TAG,), "EACH needs a metric. To list the values, group by `tag__tag_name`"),
        ((), (_CATEGORY,), "EACH needs a metric. To list the values, group by `product__category`"),
    ),
)
def test_invalid_group_by(
    engine: EhatEngine, metric_names: Sequence[str], group_by_names: Sequence[str], message: str
) -> None:
    """These are found when the query is parsed, without a plan."""
    with pytest.raises(InvalidQueryException, match=message):
        engine._query_parser.parse_and_validate_query(metric_names=metric_names, group_by_names=group_by_names)


@pytest.mark.parametrize(
    "parameter_name, value, message",
    (
        (
            "where_constraint_strs",
            f"{_TAG} = 'gift'",
            "In a filter, write EXISTS\\(order__tags WHERE tag_name = ...\\)",
        ),
        ("order_by_names", _CATEGORY, "does not match exactly one of the query items"),
        # It isn't clear which condition is meant.
        ("order_by_names", _HEAVY_TAG, "does not match exactly one of the query items"),
        ("order_by_names", "EACH(order__tags)", _ONE_FORM),
    ),
)
def test_invalid_use(engine: EhatEngine, parameter_name: str, value: str, message: str) -> None:  # noqa: D103
    with pytest.raises(InvalidQueryException, match=message):
        engine._query_parser.parse_and_validate_query(
            metric_names=("revenue",), group_by_names=(_TAG,), **{parameter_name: (value,)}  # type: ignore[arg-type]
        )


@pytest.mark.parametrize("metric_name", ("tag_count", "views"))
@pytest.mark.parametrize("name", ("tag", "tag__tag_name", "tag__tagged_at", "tag__label", "label__status"))
def test_suggested_group_by(engine: EhatEngine, metric_name: str, name: str) -> None:
    """The names in the errors for these metrics can be used."""
    engine.query(EhatQueryRequest.create(metric_names=(metric_name,), group_by_names=(name,)))


def test_longer_path_in_filter(engine: EhatEngine) -> None:  # noqa: D103
    with pytest.raises(InvalidQueryException, match="write EXISTS\\(order__customer__reviews WHERE review = ...\\)"):
        engine.explain(
            EhatQueryRequest.create(
                metric_names=("tag_count",), where_constraints=("EACH(order__customer__reviews.review) = 1",)
            )
        )


def test_field_in_two_models(it_helpers: IntegrationTestHelpers) -> None:
    """A field one link further isn't clear if two models have it."""
    manifest_yaml = (
        _create_manifest_yaml()
        + """---
semantic_model:
  name: more_products
  node_relation: {schema_name: $schema, alias: fo_products}
  primary_entity: other_product
  entities: [{name: product, type: unique, expr: product_id}]
  dimensions: [{name: category, type: categorical}]
"""
    )
    engine = _create_engine(it_helpers, manifest_yaml)
    with pytest.raises(InvalidQueryException, match="`product__category` isn't clear"):
        engine.explain(EhatQueryRequest.create(metric_names=("orders",), group_by_names=(_CATEGORY,)))


def test_queried_models(engine: EhatEngine) -> None:
    """The query and its dataflow plan include the models that are only read for the groups."""
    query_models = engine._query_parser.parse_and_validate_query(
        metric_names=("revenue",), group_by_names=(_CATEGORY,)
    ).queried_semantic_models
    plan_models = engine.explain(
        EhatQueryRequest.create(metric_names=("revenue",), group_by_names=(_CATEGORY,))
    ).dataflow_plan.source_semantic_models
    for models in (query_models, plan_models):
        if {model.semantic_model_name for model in models} != {"orders", "items", "products"}:
            pytest.fail(f"Unexpected models: {models}")


@pytest.mark.parametrize(
    "metric_names, condition, expected_count",
    (
        # Metrics of the same orders are added up in one pass.
        (("revenue", "orders", "average_amount"), "weight = 1", 1),
        # This one compares two days of the same subquery.
        (("revenue_change",), "weight = 1", 1),
        # A random condition has a new result for each use, as in a filter.
        (("revenue_change",), "weight > RANDOM()", 2),
    ),
)
def test_reads_of_the_groups(
    engine: EhatEngine, metric_names: Sequence[str], condition: str, expected_count: int
) -> None:
    """The groups are joined as few times as the metrics are aggregated."""
    sql = engine.explain(
        EhatQueryRequest.create(
            metric_names=metric_names,
            group_by_names=("metric_time__day", f"EACH(order__tags.tag_name WHERE {condition})"),
        )
    ).sql_statement.sql
    if sql.count(condition) != expected_count:
        pytest.fail(f"Expected the condition {expected_count} times in\n{sql}")


@pytest.mark.parametrize("renderer", _RENDERERS, ids=lambda renderer: renderer.__class__.__name__)
@pytest.mark.parametrize("level", (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5))
def test_rendered_groups(engine: EhatEngine, renderer: DefaultSqlPlanRenderer, level: SqlOptimizationLevel) -> None:
    """All engines quote the names that are SQL words. Only DuckDB and the SQL for PostgreSQL can run here."""
    sql_plan = engine.explain(
        EhatQueryRequest.create(
            metric_names=("revenue",),
            group_by_names=("EACH(order__order_notes.type WHERE type <> 'internal')",),
            sql_optimization_level=level,
        )
    ).convert_to_sql_plan_result.sql_plan
    sql = renderer.render_sql_plan(sql_plan).sql
    # e.g. `("type" <> 'internal') AND "type" IS NOT NULL` and `order_notes."type" AS each_order__order_notes__type`
    for pattern in (
        r"\(([`\"])type\1 <> 'internal'\) AND ([`\"])type\2 IS NOT NULL",
        r"\w+\.([`\"])type\1 AS each_order__order_notes__type",
    ):
        if re.search(pattern, sql, re.IGNORECASE) is None:
            pytest.fail(f"Expected {pattern} in\n{sql}")


def test_listed_collections(engine: EhatEngine) -> None:
    """Fields for `EACH` are the ones that work, and it isn't listed as a normal group-by."""
    name_to_collection = {collection.dunder_name: collection for collection in engine.list_collections(["orders"])}
    tag_field_names = name_to_collection["order__tags"].each_field_names
    if set(tag_field_names) != {
        "tag_name",
        "weight",
        "is_heavy",
        "tag",
        "label",
        "label__label_group",
        "label__status",
    }:
        pytest.fail(f"Unexpected fields: {tag_field_names}")
    for collection in name_to_collection.values():
        if collection.group_by_example is not None:
            engine.explain(
                EhatQueryRequest.create(metric_names=("orders",), group_by_names=(collection.group_by_example,))
            )
    names_without_example = {name for name, item in name_to_collection.items() if item.group_by_example is None}
    # An order is one of the orders of its customer.
    if names_without_example != {"customer__orders"}:
        pytest.fail(f"Unexpected collections: {names_without_example}")
    if any("each" in str(item).lower() for item in engine.list_group_bys(metric_names=["orders"])):
        pytest.fail("EACH must not be listed as a group-by")


def test_dimension_values(engine: EhatEngine) -> None:  # noqa: D103
    values = engine.get_dimension_values(metric_names=["revenue"], get_group_by_values=_TAG)
    if set(values) != {"None", "gift", "sale"}:
        pytest.fail(f"Unexpected values: {values}")


def test_different_groups_are_not_combined(engine: EhatEngine) -> None:
    """Optimizers combine nodes that are functionally identical."""
    nodes = []
    for each in (_TAG, _TAG, _HEAVY_TAG):
        plan = engine.explain(
            EhatQueryRequest.create(
                metric_names=("revenue",), group_by_names=(each,), dataflow_plan_optimizations=frozenset()
            )
        ).dataflow_plan
        node = plan.sink_node
        while node.id_prefix() is not JoinToEachNode.id_prefix():
            (node,) = node.parent_nodes
        nodes.append(node)
    if not nodes[0].functionally_identical(nodes[1]) or nodes[0].functionally_identical(nodes[2]):
        pytest.fail("Only nodes with the same condition are identical")


def test_time_range_of_a_parsed_query(engine: EhatEngine) -> None:
    """The time range can be changed after the query is parsed."""
    query_spec = engine._query_parser.parse_and_validate_query(
        metric_names=("revenue",), group_by_names=(_TAG,)
    ).query_spec
    if query_spec.each is None or query_spec.with_time_range_constraint(None) != query_spec:
        pytest.fail(f"Unexpected query: {query_spec}")
