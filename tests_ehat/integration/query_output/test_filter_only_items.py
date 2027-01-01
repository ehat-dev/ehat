"""Tests filters on a child model, i.e. one with many rows for each row of the metric's model.

The tables in `_TABLES_SQL`. `gift` is on order 1 three times and on order 2 once. Order 4 has no tags, and the tag of
order 5 has no name.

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
CREATE TABLE $schema.fo_order_notes AS SELECT * FROM (VALUES
    (1, 1, 'a', 'internal'), (2, 4, 'b', 'internal'), (3, 4, 'b', 'public')
) AS t (note_id, order_id, author, visibility);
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
    # Also the name of a dimension of `order_notes`.
    - {name: visibility, type: categorical, expr: "'from orders'"}
---
semantic_model:
  name: order_tags
  node_relation: {schema_name: $schema, alias: fo_order_tags}
  entities:
    - {name: tag, type: primary, expr: tag_id}
    - {name: order, type: foreign, expr: order_id}
  dimensions:
    - {name: tag_name, type: categorical}
    - {name: weight, type: categorical}
    - {name: is_heavy, type: categorical, expr: weight > 2}
    - {name: tagged_at, type: time, type_params: {time_granularity: day}}
---
semantic_model:
  name: order_notes
  node_relation: {schema_name: $schema, alias: fo_order_notes}
  entities:
    - {name: note, type: primary, expr: note_id}
    - {name: order, type: foreign, expr: order_id}
  dimensions:
    - {name: author, type: categorical}
    - {name: visibility, type: categorical}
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
# As an item of a filter, this has the same column name as the dimension of `order_tags`: `order__weight`
metric:
  name: weight
  type: simple
  type_params: {measure: revenue}
---
metric:
  name: gift_revenue
  type: simple
  type_params: {measure: revenue}
  filter: "{{ Dimension('order__tag_name') }} = 'gift'"
---
metric:
  name: sale_revenue
  type: simple
  type_params: {measure: revenue}
  filter: "{{ Dimension('order__tag_name') }} = 'sale'"
---
metric:
  name: gift_share
  type: ratio
  type_params:
    numerator: {name: orders, alias: gift_orders, filter: "{{ Dimension('order__tag_name') }} = 'gift'"}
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
  filter: "{{ Dimension('order__tag_name') }} = 'gift'"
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
      base_measure: {name: orders, filter: "{{ Dimension('order__tag_name') }} = 'sale'"}
      conversion_measure: {name: reviews, filter: "{{ Dimension('review__direction') }} = 'up'"}
      entity: customer
      window: 7 days
"""

_TAG_NAME = "{{ Dimension('order__tag_name') }}"
_WEIGHT = "{{ Dimension('order__weight') }}"
_METRIC_WEIGHT = "{{ Metric('weight', ['order']) }}"
_IS_GIFT = f"{_TAG_NAME} = 'gift'"
_IS_SALE = f"{_TAG_NAME} = 'sale'"
_UNTIL_DAY_4 = "{{ TimeDimension('metric_time', 'day') }} <= '2020-01-04'"

_DAY_1, _DAY_2, _DAY_3 = (datetime.datetime(2020, 1, day) for day in (1, 2, 3))


@pytest.fixture
def engine(it_helpers: IntegrationTestHelpers) -> Iterator[EhatEngine]:
    """An engine for the orders and tags in the description of this file."""
    schema = it_helpers.source_schema
    table_names = ("orders", "order_tags", "order_notes", "customers", "reviews", "review_votes")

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
                filepath="filter_only_items.yaml",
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
    """Check the result with and without optimizers.

    The query for DuckDB has a `SEMI JOIN`. Most engines don't have those, so this also runs the query for one that uses
    `EXISTS`, as DuckDB can run that too.
    """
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
        # One filter is about one tag. Order 2 has a gift tag and a heavy tag, but no heavy gift tag.
        ((f"{_IS_GIFT} AND {_WEIGHT} > 2",), 10),
        ((_IS_GIFT, f"{_WEIGHT} > 2"), 30),
        ((_IS_GIFT, _IS_SALE), 20),
        ((f"{_IS_GIFT} OR {_IS_SALE}",), 70),
        # There is a tag that isn't a gift. That's true for order 2, which also has a gift tag.
        ((f"{_TAG_NAME} != 'gift'",), 60),
        ((f"NOT ({_IS_GIFT})",), 60),
        # There is a tag without a name. Order 4 has no tags at all.
        ((f"{_TAG_NAME} IS NULL",), 160),
        ((f"COALESCE({_TAG_NAME}, 'none') = 'none'",), 160),
        (("{{ Dimension('order__is_heavy') }}",), 30),
        (("{{ TimeDimension('order__tagged_at', 'month') }} = '2020-02-01'",), 10),
        (("{{ Dimension('order__tagged_at').grain('month') }} = '2020-03-01'",), 20),
        (("{{ Dimension('order__tagged_at').date_part('month') }} = 1",), 230),
        (("{{ TimeDimension('order__tagged_at') }} = '2020-01-06'",), 40),
        (("DATE_DIFF('day', TIMESTAMP '2020-01-01', {{ TimeDimension('order__tagged_at', 'day') }}) > 40",), 20),
        ((f"regexp_matches({_TAG_NAME}, '^s')",), 60),
        # The metric and the dimension have the same column name.
        ((_METRIC_WEIGHT + " > 15", f"{_WEIGHT} > 2"), 20),
        # Two child models.
        ((_IS_GIFT, "{{ Dimension('order__author') }} = 'a'"), 10),
        # With filters on the order and the customer.
        ((_IS_SALE, "{{ Dimension('order__status') }} = 'open'"), 20),
        ((_IS_SALE, "{{ Dimension('customer__region') }} = 'west'"), 40),
        # The order's own dimension takes precedence over the one of the notes.
        (("{{ Dimension('order__visibility') }} = 'internal'",), None),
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
        (("gift_revenue", "sale_revenue"), (), ("{{ Dimension('order__status') }} = 'open'",), ((30, 20),)),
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
        (("latest_revenue",), (), (f"{_WEIGHT} = 1",), ((160,),)),
        (("revenue_to_date",), (), (_IS_GIFT,), ((30,),)),
        (("revenue_last_2_days",), ("metric_time__day",), (_IS_GIFT,), ((_DAY_1, 10), (_DAY_2, 30), (_DAY_3, 20))),
        (("revenue_change",), ("metric_time__day",), (_IS_GIFT,), ((_DAY_1, 10), (_DAY_2, 10), (_DAY_3, None))),
        # Customer c1 has 30 of gift revenue.
        (("revenue",), (), ("{{ Metric('gift_revenue', ['customer']) }} > 5",), ((30,),)),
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
def test_same_as_filter_on_the_entity(
    engine: EhatEngine, it_helpers: IntegrationTestHelpers, metric_name: str, group_by_names: Sequence[str]
) -> None:
    """A filter for gifts has to be the same as one that lists the orders, also when dates without orders are added."""
    expected = engine.query(
        EhatQueryRequest.create(
            metric_names=(metric_name,),
            group_by_names=group_by_names,
            where_constraints=("{{ Entity('order') }} IN (1, 2)", _UNTIL_DAY_4),
        )
    ).result_df
    if expected is None or len(expected.rows) == 0:
        pytest.fail("There are no rows to compare")
    _check_rows(engine, it_helpers.sql_client, (metric_name,), (_IS_GIFT, _UNTIL_DAY_4), expected.rows, group_by_names)


@pytest.mark.parametrize(
    "where, message",
    (
        # With `OR`, order 4 matches as it's open. It has no tags, so an `EXISTS` for the whole filter would drop it.
        (f"{_IS_GIFT} OR {{{{ Dimension('order__status') }}}} = 'open'", "Split this filter"),
        (f"{_IS_GIFT} AND {{{{ Dimension('order__author') }}}} = 'a'", "Split this filter"),
        (f"{_METRIC_WEIGHT} > 15 OR {_WEIGHT} > 2", "Split this filter"),
        # The name is only valid as a child of orders.
        (
            "{{ Dimension('order__tag_name', entity_path=['customer']) }} = 'gift'",
            "does not match any of the available",
        ),
    ),
)
def test_invalid_items(engine: EhatEngine, where: str, message: str) -> None:
    """These are found when the query is parsed, without a plan."""
    with pytest.raises(InvalidQueryException, match=message):
        engine._query_parser.parse_and_validate_query(metric_names=("orders",), where_constraint_strs=(where,))


def test_invalid_items_in_metric_definition(it_helpers: IntegrationTestHelpers) -> None:
    """The filter of a metric is checked like one in a query."""
    old_filter = """filter: "{{ Dimension('order__tag_name') }} = 'sale'"\n---"""
    new_filter = old_filter.replace("'sale'", "'sale' OR {{ Dimension('order__status') }} = 'open'")
    engine = _create_engine(it_helpers, _MANIFEST_YAML.replace(old_filter, new_filter))
    with pytest.raises(InvalidQueryException, match="Split this filter"):
        engine._query_parser.parse_and_validate_query(metric_names=("sale_revenue",))


@pytest.mark.parametrize(
    "where, message",
    (
        (f"{_IS_GIFT} OR order__status = 'open'", "Split this filter(.|\n)*other columns: 'order__status'"),
        # The columns aren't known if the SQL can't be parsed, or if the parser reads the first column as a time unit.
        (f"{_TAG_NAME} ~ 'gift' OR order__status = 'open'", "Can't find the columns"),
        (
            "DATE_TRUNC(order__status, {{ TimeDimension('order__tagged_at', 'day') }}) = '2020-01-01'",
            "Can't find the columns",
        ),
    ),
)
def test_invalid_columns(engine: EhatEngine, where: str, message: str) -> None:
    """Columns without a template are only known in the rendered SQL, so these are found with the plan."""
    with pytest.raises(InvalidQueryException, match=message):
        engine.explain(EhatQueryRequest.create(metric_names=("orders",), where_constraints=(where,)))


def test_ambiguous_name(it_helpers: IntegrationTestHelpers) -> None:
    """The name of a dimension in two child models can't be resolved."""
    engine = _create_engine(it_helpers, _MANIFEST_YAML.replace("{name: author,", "{name: tag_name, expr: author,"))
    with pytest.raises(InvalidQueryException, match="ambiguous(.|\n)*'order_notes' and semantic model 'order_tags'"):
        engine.explain(EhatQueryRequest.create(metric_names=("orders", "revenue"), where_constraints=(_IS_GIFT,)))

    # Reviews don't have an order, so another name for one of the dimensions wouldn't help.
    with pytest.raises(InvalidQueryException) as exception_info:
        engine.explain(EhatQueryRequest.create(metric_names=("orders", "reviews"), where_constraints=(_IS_GIFT,)))
    if "ambiguous" in str(exception_info.value):
        pytest.fail(f"Unexpected error: {exception_info.value}")


@pytest.mark.parametrize(
    "old, new",
    (
        # A tag that is only valid for some dates.
        (
            "- {name: weight, type: categorical}",
            """- {name: valid_from, type: time, type_params: {time_granularity: day, validity_params: {is_start: true}}}
    - {name: valid_to, type: time, type_params: {time_granularity: day, validity_params: {is_end: true}}}""",
        ),
        # Tags and orders that belong to the same partition.
        (
            "- {name: status, type: categorical}",
            "- {name: tagged_at, type: time, is_partition: true, type_params: {time_granularity: day}}",
        ),
    ),
)
def test_models_that_need_more_than_the_entity(it_helpers: IntegrationTestHelpers, old: str, new: str) -> None:
    """If the entity isn't enough to match rows, the filter would have wrong results, so it's not available."""
    manifest_yaml = _MANIFEST_YAML.replace(old, new)
    if "is_partition" in new:
        manifest_yaml = manifest_yaml.replace(
            "{name: tagged_at, type: time, type_params", "{name: tagged_at, type: time, is_partition: true, type_params"
        )
    engine = _create_engine(it_helpers, manifest_yaml)
    with pytest.raises(InvalidQueryException, match="does not match any of the available"):
        engine.explain(EhatQueryRequest.create(metric_names=("orders",), where_constraints=(_IS_GIFT,)))


@pytest.mark.parametrize("group_by_name", ("order__tag_name", "order__tagged_at", "order__tagged_at__month"))
def test_group_by_is_rejected(engine: EhatEngine, group_by_name: str) -> None:  # noqa: D103
    for metric_name in ("orders", "gift_share"):
        with pytest.raises(InvalidQueryException, match="can only be used in a filter"):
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
    """All engines compare the quoted entity of an order with the one of a tag. Only DuckDB can run in this test."""
    sql_plan = engine.explain(
        EhatQueryRequest.create(metric_names=("revenue",), where_constraints=(_IS_GIFT,), sql_optimization_level=level)
    ).convert_to_sql_plan_result.sql_plan
    sql = renderer.render_sql_plan(sql_plan).sql
    is_semi_join = renderer.EXPR_RENDERER.sql_engine in (SqlEngine.DUCKDB, SqlEngine.DATABRICKS)
    # e.g. `subq_3."order" = subq_4."order"`
    match = re.search(r"(subq_\d+)\.([`\"])order\2 = (subq_\d+)\.\2order\2", sql, re.IGNORECASE)
    if match is None or match[1] == match[3] or ("SEMI JOIN" if is_semi_join else "WHERE EXISTS (") not in sql:
        pytest.fail(f"Expected a match of orders and tags in\n{sql}")


def test_queried_models(engine: EhatEngine) -> None:
    """The query and its dataflow plan include the model of the metric and the child model."""
    query_models = engine._query_parser.parse_and_validate_query(
        metric_names=("orders",), where_constraint_strs=(_IS_GIFT,)
    ).queried_semantic_models
    plan_models = engine.explain(
        EhatQueryRequest.create(metric_names=("orders",), where_constraints=(_IS_GIFT,))
    ).dataflow_plan.source_semantic_models
    for models in (query_models, plan_models):
        if {model.semantic_model_name for model in models} != {"orders", "order_tags"}:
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


def test_listed_dimensions(engine: EhatEngine) -> None:
    """Filter-only dimensions are only listed on request, and never with the items for the group-by."""
    names_and_flags = {
        (dimension.dunder_name, dimension.filter_only)
        for dimension in engine.list_dimensions(metric_names=["orders"], include_filter_only=True)
    }
    group_by_names = {"metric_time__day", "order__ordered_at", "order__status", "order__visibility", "customer__region"}
    filter_only_names = {
        "order__tag_name",
        "order__weight",
        "order__is_heavy",
        "order__tagged_at",
        "order__author",
    }
    if names_and_flags != {(name, False) for name in group_by_names} | {(name, True) for name in filter_only_names}:
        pytest.fail(f"Unexpected dimensions: {names_and_flags}")

    orders_metric = next(metric for metric in engine.list_metrics() if metric.name == "orders")
    for dimensions in (
        engine.list_dimensions(metric_names=["orders"]),
        engine.simple_dimensions_for_metrics(["orders"]),
        orders_metric.dimensions,
    ):
        if {dimension.dunder_name for dimension in dimensions} != group_by_names:
            pytest.fail(f"Unexpected dimensions: {dimensions}")
    if any("tag" in str(item) for item in engine.list_group_bys(metric_names=["orders"])):
        pytest.fail("Filter-only dimensions must not be listed as a group-by")

    # Reviews can't be filtered by tags, so this isn't valid for both metrics.
    if any(
        dimension.filter_only
        for dimension in engine.list_dimensions(metric_names=["orders", "reviews"], include_filter_only=True)
    ):
        pytest.fail("Only dimensions that are valid for all metrics should be listed")
