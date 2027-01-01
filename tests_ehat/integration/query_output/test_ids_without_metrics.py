"""Tests the IDs in queries without metrics, where a FULL OUTER JOIN keeps the rows that are in only one of the tables.

The tables in `_TABLES_SQL`. Each row below is an order, and a table has the order if there's a value.

    order  customer  status  price  tags        notes
    1      c1        open    10     gift        1
    2      c1        open    20     gift, sale
    3      c2        closed  20     sale
    4      c2        open                       2, 3
    5                closed
    7                        70     gift
    8                                           5
    9                        90                 6

Note 4 has no order. Customer c4 has no orders.
"""

from __future__ import annotations

import datetime
import logging
import textwrap
from collections.abc import Sequence
from string import Template
from typing import Tuple

import pytest
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration

from ehat.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from ehat.protocols.sql_client import SqlClient, SqlEngine
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from ehat.sql.render.postgres import PostgresSQLSqlPlanRenderer
from ehat.sql.sql_plan import SqlPlan
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from ehat_semantic_interfaces.parsing.dir_to_model import parse_yaml_files_to_validation_ready_semantic_manifest
from ehat_semantic_interfaces.parsing.objects import YamlConfigFile
from ehat_semantic_interfaces.validations.semantic_manifest_validator import SemanticManifestValidator
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture
from tests_ehat.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)

_Row = Tuple[object, ...]

_TABLES_SQL = """
CREATE TABLE $schema.ids_orders AS SELECT * FROM (VALUES
    (1, 'c1', 'open'), (2, 'c1', 'open'), (3, 'c2', 'closed'), (4, 'c2', 'open'), (5, NULL, 'closed')
) AS t (order_id, customer_id, status);
CREATE TABLE $schema.ids_prices AS SELECT * FROM (VALUES
    (1, 10), (2, 20), (3, 20), (7, 70), (9, 90)
) AS t (order_id, price);
CREATE TABLE $schema.ids_notes AS SELECT * FROM (VALUES
    (1, 1), (2, 4), (3, 4), (4, NULL), (5, 8), (6, 9)
) AS t (note_id, order_id);
CREATE TABLE $schema.ids_tags AS SELECT * FROM (VALUES
    (1, 1, 'gift'), (2, 2, 'gift'), (3, 2, 'sale'), (4, 3, 'sale'), (5, 7, 'gift')
) AS t (tag_id, order_id, tag_name);
CREATE TABLE $schema.ids_customers AS SELECT * FROM (VALUES
    ('c1', 'east'), ('c2', 'west'), ('c4', 'east')
) AS t (customer_id, region);
CREATE TABLE $schema.ids_visits AS SELECT * FROM (VALUES
    (1, 'a', TIMESTAMP '2020-01-01')
) AS t (visit_id, page_id, ds);
CREATE TABLE $schema.ids_titles AS SELECT * FROM (VALUES
    ('a', 'old', TIMESTAMP '2020-01-01'), ('a', 'new', TIMESTAMP '2020-01-02'), ('b', 'b', TIMESTAMP '2020-01-01'),
    ('c', 'c', TIMESTAMP '2020-01-01')
) AS t (page_id, title, ds);
CREATE TABLE $schema.ids_sizes AS SELECT * FROM (VALUES
    ('a', 1, TIMESTAMP '2020-01-01'), ('a', 2, TIMESTAMP '2020-01-02'), ('b', 3, TIMESTAMP '2020-01-01'),
    ('c', 4, TIMESTAMP '2020-01-02')
) AS t (page_id, size, ds);
CREATE TABLE $schema.ids_links AS SELECT * FROM (VALUES
    (1, 'd', 'a')
) AS t (link_id, page_id, from_page_id);
"""

_MANIFEST_YAML = """
project_configuration:
  time_spines:
    - node_relation: {alias: mf_time_spine, schema_name: $schema}
      primary_column: {name: ds, time_granularity: day}
---
semantic_model:
  name: orders
  node_relation: {schema_name: $schema, alias: ids_orders}
  entities:
    - {name: order, type: primary, expr: order_id}
    - {name: customer, type: foreign, expr: customer_id}
  dimensions: [{name: status, type: categorical}]
---
semantic_model:
  name: prices
  node_relation: {schema_name: $schema, alias: ids_prices}
  entities: [{name: order, type: primary, expr: order_id}]
  dimensions: [{name: price, type: categorical}]
---
semantic_model:
  name: notes
  node_relation: {schema_name: $schema, alias: ids_notes}
  entities:
    - {name: note, type: primary, expr: note_id}
    - {name: order, type: foreign, expr: order_id}
---
semantic_model:
  name: tags
  node_relation: {schema_name: $schema, alias: ids_tags}
  defaults: {agg_time_dimension: tagged_at}
  entities:
    - {name: tag, type: primary, expr: tag_id}
    - {name: order, type: foreign, expr: order_id, related_name: tags}
  measures: [{name: tag_count, expr: "1", agg: sum, create_metric: true}]
  dimensions:
    - {name: tag_name, type: categorical}
    - {name: tagged_at, type: time, expr: "TIMESTAMP '2020-01-01'", type_params: {time_granularity: day}}
---
semantic_model:
  name: customers
  node_relation: {schema_name: $schema, alias: ids_customers}
  entities: [{name: customer, type: primary, expr: customer_id}]
  dimensions: [{name: region, type: categorical}]
---
semantic_model:
  name: visits
  node_relation: {schema_name: $schema, alias: ids_visits}
  entities: [{name: visit, type: primary, expr: visit_id}, {name: page, type: foreign, expr: page_id}]
  dimensions: [{name: ds, type: time, is_partition: true, type_params: {time_granularity: day}}]
---
semantic_model:
  name: links
  node_relation: {schema_name: $schema, alias: ids_links}
  entities:
    - {name: link, type: primary, expr: link_id}
    - {name: page, type: foreign, expr: page_id}
    - {name: from_page, type: foreign, expr: from_page_id}
---
# The same table as `titles`, for the page that has the link.
semantic_model:
  name: from_pages
  node_relation: {schema_name: $schema, alias: ids_titles}
  entities: [{name: from_page, type: primary, expr: page_id}]
  dimensions: [{name: ds, type: time, is_partition: true, type_params: {time_granularity: day}}]
---
semantic_model:
  name: titles
  node_relation: {schema_name: $schema, alias: ids_titles}
  entities: [{name: page, type: primary, expr: page_id}]
  dimensions:
    - {name: title, type: categorical}
    - {name: ds, type: time, is_partition: true, type_params: {time_granularity: day}}
---
semantic_model:
  name: sizes
  node_relation: {schema_name: $schema, alias: ids_sizes}
  defaults: {agg_time_dimension: ds}
  primary_entity: page_size
  entities: [{name: page, type: unique, expr: page_id}]
  measures: [{name: size_count, expr: "1", agg: sum, create_metric: true}]
  dimensions:
    - {name: size, type: categorical}
    - {name: ds, type: time, is_partition: true, type_params: {time_granularity: day}}
"""

# Plain SQL for the rows of several tables, written without a FULL OUTER JOIN.
_NOTES_AND_ORDERS = """
SELECT n.note_id AS note, n.order_id AS "order", n.order_id AS note__order, o.status AS order__status
FROM $schema.ids_notes n LEFT JOIN $schema.ids_orders o ON o.order_id = n.order_id
UNION ALL
SELECT NULL, order_id, order_id, status
FROM $schema.ids_orders WHERE order_id NOT IN (SELECT order_id FROM $schema.ids_notes WHERE order_id IS NOT NULL)
"""
_NOTES_ORDERS_AND_PRICES = """
SELECT n.note_id AS note, x.order_id AS "order", x.order_id AS note__order, o.status AS order__status,
    p.price AS order__price
FROM (
    SELECT order_id FROM $schema.ids_notes
    UNION SELECT order_id FROM $schema.ids_orders
    UNION SELECT order_id FROM $schema.ids_prices
) x
LEFT JOIN $schema.ids_notes n ON n.order_id IS NOT DISTINCT FROM x.order_id
LEFT JOIN $schema.ids_orders o ON o.order_id = x.order_id
LEFT JOIN $schema.ids_prices p ON p.order_id = x.order_id
"""
_ORDERS_PRICES_AND_CUSTOMERS = """
SELECT o.order_id AS "order", o.customer_id AS customer, o.customer_id AS order__customer, o.status AS order__status,
    p.price AS order__price, c.region AS customer__region
FROM $schema.ids_orders o
LEFT JOIN $schema.ids_prices p ON p.order_id = o.order_id
LEFT JOIN $schema.ids_customers c ON c.customer_id = o.customer_id
UNION ALL
SELECT order_id, NULL, NULL, NULL, price, NULL
FROM $schema.ids_prices WHERE order_id NOT IN (SELECT order_id FROM $schema.ids_orders)
UNION ALL
SELECT NULL, customer_id, customer_id, NULL, NULL, region
FROM $schema.ids_customers
WHERE customer_id NOT IN (SELECT customer_id FROM $schema.ids_orders WHERE customer_id IS NOT NULL)
"""

_IS_PAGE_C = "{{ Dimension('page__title') }} = 'c' OR {{ Dimension('page__size') }} = 4"
_IS_JANUARY_1_OR_2 = "{{ TimeDimension('metric_time', 'day') }} BETWEEN '2020-01-01' AND '2020-01-02'"
_JANUARY_1_AND_2 = (datetime.datetime(2020, 1, 1), datetime.datetime(2020, 1, 2))
_IS_GIFT = "EXISTS(order__tags WHERE tag_name = 'gift')"
_IS_GIFT_SQL = """EXISTS (SELECT 1 FROM $schema.ids_tags t WHERE t.order_id = r."order" AND t.tag_name = 'gift')"""


@pytest.fixture(scope="module")
def engine(
    sql_client: SqlClient, create_source_tables: bool, ehat_test_configuration: EhatTestConfiguration
) -> EhatEngine:
    """An engine for the tables in the description of this file."""
    if sql_client.sql_engine_type not in (SqlEngine.DUCKDB, SqlEngine.POSTGRES):
        pytest.skip("Skipping as the SQL for the tables is only for DuckDB and PostgreSQL")
    schema = ehat_test_configuration.ehat_source_schema
    for table_name in ("orders", "prices", "notes", "tags", "customers", "visits", "links", "titles", "sizes"):
        sql_client.execute(f"DROP TABLE IF EXISTS {schema}.ids_{table_name}")
    for statement in Template(_TABLES_SQL).substitute(schema=schema).strip().split(";")[:-1]:
        sql_client.execute(statement)
    manifest = parse_yaml_files_to_validation_ready_semantic_manifest(
        [
            YamlConfigFile(
                filepath="orders.yaml", contents=Template(textwrap.dedent(_MANIFEST_YAML)).substitute(schema=schema)
            )
        ]
    ).semantic_manifest
    SemanticManifestValidator[PydanticSemanticManifest]().checked_validations(manifest)
    return EhatEngineTestFixture.from_parameters(sql_client, manifest).ehat_engine


def _check_plan(
    sql_plan: SqlPlan, it_helpers: IntegrationTestHelpers, expected_rows: Sequence[_Row], description: str
) -> None:
    """Run the SQL for the tested engine. DuckDB can also run the SQL for PostgreSQL."""
    renderers = [it_helpers.sql_client.sql_plan_renderer]
    if it_helpers.sql_client.sql_engine_type is SqlEngine.DUCKDB:
        renderers.append(PostgresSQLSqlPlanRenderer())
    for renderer in renderers:
        sql = renderer.render_sql_plan(sql_plan).sql
        rows = it_helpers.sql_client.query(sql).rows
        if sorted(rows, key=str) != sorted(expected_rows, key=str):
            pytest.fail(f"{description}: expected {expected_rows}, got {rows} from\n{sql}")


def _check_rows(
    engine: EhatEngine,
    it_helpers: IntegrationTestHelpers,
    caplog: pytest.LogCaptureFixture,
    group_by_names: Sequence[str],
    where: Sequence[str],
    expected_rows: Sequence[_Row],
) -> None:
    """Check the result with and without optimizers. The engine only logs an error of an optimizer, so look for those."""
    for level, optimizations in (
        (SqlOptimizationLevel.O0, frozenset[DataflowPlanOptimization]()),
        (SqlOptimizationLevel.O5, frozenset[DataflowPlanOptimization]()),
        (SqlOptimizationLevel.O5, DataflowPlanOptimization.all_optimizations()),
    ):
        result = engine.explain(
            EhatQueryRequest.create(
                group_by_names=group_by_names,
                where_constraints=where,
                sql_optimization_level=level,
                dataflow_plan_optimizations=optimizations,
            )
        )
        _check_plan(result.convert_to_sql_plan_result.sql_plan, it_helpers, expected_rows, f"{level}, {optimizations}")
    errors = [record.getMessage() for record in caplog.records if record.levelno >= logging.ERROR]
    if errors:
        pytest.fail(f"Unexpected errors: {errors}")


@pytest.mark.parametrize(
    "group_by_names, where, expected_rows",
    (
        # Orders 2, 3 and 5 have no notes.
        (
            ("note", "order", "order__status"),
            (),
            (
                (1, 1, "open"),
                (2, 4, "open"),
                (3, 4, "open"),
                (4, None, None),
                (5, 8, None),
                (6, 9, None),
                (None, 2, "open"),
                (None, 3, "closed"),
                (None, 5, "closed"),
            ),
        ),
        (
            ("note", "order__status"),
            ("NOT {{ Entity('order') }} IN (2)", "{{ Dimension('order__status') }} IS NOT NULL"),
            ((1, "open"), (2, "open"), (3, "open"), (None, "closed")),
        ),
        # Order 2 is open and has a gift tag, and order 3 has no gift tag.
        (
            ("note", "order__status"),
            (f"NOT {_IS_GIFT}", "{{ Dimension('order__status') }} IS NOT NULL"),
            ((2, "open"), (3, "open"), (None, "closed")),
        ),
        # Orders 2 and 3 are in the last two tables. They're one row, also without the ID in the result.
        (
            ("note", "order__status", "order__price"),
            (f"NOT {_IS_GIFT}",),
            (
                (2, "open", None),
                (3, "open", None),
                (4, None, None),
                (5, None, None),
                (6, None, 90),
                (None, "closed", 20),
                (None, "closed", None),
            ),
        ),
        # Here, one of the tables is the number of tags for each order. Order 7 is only there.
        (
            ("note", "order", "order__status"),
            ("{{ Metric('tag_count', ['order']) }} >= 1",),
            ((1, 1, "open"), (None, 2, "open"), (None, 3, "closed"), (None, 7, None)),
        ),
        # An order without tags has 0, also order 5 without notes. Note 4 has no order to count for.
        (
            ("note", "order", "order__status"),
            ("{{ Metric('tag_count', ['order']) }} = 0",),
            ((2, 4, "open"), (3, 4, "open"), (5, 8, None), (6, 9, None), (None, 5, "closed")),
        ),
        # Tables with a partition are joined on it as well. Page `b` and the new title of page `a` have no visits.
        (
            ("visit", "page", "page__title", "page__size"),
            (),
            (
                (1, "a", "old", 1),
                (None, "a", "new", 2),
                (None, "b", "b", 3),
                (None, "c", "c", None),
                (None, "c", None, 4),
            ),
        ),
        # Links have no partition. Page `c` has a title only for January 1 and a size only for January 2, so that's two rows.
        (
            ("link", "page", "page__title", "page__size"),
            (_IS_PAGE_C,),
            ((None, "c", "c", None), (None, "c", None, 4)),
        ),
        (
            ("link", "page__title", "page__size"),
            (_IS_PAGE_C,),
            ((None, "c", None), (None, None, 4)),
        ),
        # The number of sizes of a page is for all dates, so page `c` has both a title and a size here.
        (
            ("link", "page", "page__title"),
            ("{{ Metric('size_count', ['page']) }} = 1",),
            ((None, "b", "b"), (None, "c", "c")),
        ),
        # The first joined table has dates too, but for another ID. So it doesn't matter for the join with the titles.
        (
            ("from_page__ds__day", "from_page__ds__month", "link", "page", "page__title"),
            ("{{ Metric('size_count', ['page']) }} = 1",),
            ((None, None, None, "b", "b"), (None, None, None, "c", "c")),
        ),
        # Each order is there for each day, also orders 2, 3 and 7 without notes.
        (
            ("metric_time__day", "note", "order"),
            ("{{ Metric('tag_count', ['order']) }} >= 1", _IS_JANUARY_1_OR_2),
            tuple((day, *row) for day in _JANUARY_1_AND_2 for row in ((1, 1), (None, 2), (None, 3), (None, 7))),
        ),
        (
            ("metric_time__day", "note", "order", "order__status"),
            ("{{ Metric('tag_count', ['order']) }} = 0", _IS_JANUARY_1_OR_2),
            tuple(
                (day, *row)
                for day in _JANUARY_1_AND_2
                for row in ((2, 4, "open"), (3, 4, "open"), (5, 8, None), (6, 9, None), (None, 5, "closed"))
            ),
        ),
        # Every page has a size, also the ones without a visit, and no page has two values for the count.
        (
            ("visit", "page", "page__title"),
            ("{{ Metric('size_count', ['page']) }} = 0",),
            (),
        ),
        (
            ("visit", "page", "page__title"),
            ("{{ Metric('size_count', ['page']) }} = 1",),
            ((None, "b", "b"), (None, "c", "c")),
        ),
        (
            ("link", "page", "page__title", "page__size"),
            ("{{ Metric('size_count', ['page']) }} = 0",),
            ((1, "d", None, None),),
        ),
    ),
    ids=(
        "id",
        "filter_on_id",
        "exists",
        "three_tables",
        "metric_filter",
        "metric_filter_without_rows",
        "partitions",
        "partitions_not_in_first_table",
        "partitions_not_in_first_table_without_id",
        "metric_filter_with_partitions",
        "partitions_for_different_ids",
        "metric_filter_with_dates",
        "metric_filter_without_rows_with_dates",
        "no_count_of_0_with_partitions",
        "count_of_1_with_partitions",
        "count_of_0_with_partitions_not_in_first_table",
    ),
)
def test_row_in_joined_table_only(  # noqa: D103
    engine: EhatEngine,
    it_helpers: IntegrationTestHelpers,
    caplog: pytest.LogCaptureFixture,
    group_by_names: Sequence[str],
    where: Sequence[str],
    expected_rows: Sequence[_Row],
) -> None:
    _check_rows(engine, it_helpers, caplog, group_by_names, where, expected_rows)


@pytest.mark.parametrize(
    "where, where_sql",
    (
        (None, "TRUE"),
        ("{{ Entity('order') }} IN (2, 7)", '"order" IN (2, 7)'),
        ("NOT {{ Entity('order') }} IN (2)", 'NOT "order" IN (2)'),
        ("{{ Entity('order') }} IS NULL", '"order" IS NULL'),
        (_IS_GIFT, _IS_GIFT_SQL),
        (f"NOT {_IS_GIFT}", f"NOT {_IS_GIFT_SQL}"),
        (
            f"{_IS_GIFT} OR {{{{ Dimension('order__status') }}}} = 'closed'",
            f"{_IS_GIFT_SQL} OR order__status = 'closed'",
        ),
    ),
    ids=("all", "order_in", "order_not_in", "no_order", "gift", "not_gift", "gift_or_closed"),
)
@pytest.mark.parametrize(
    "tables_sql, group_by_names",
    (
        (_NOTES_AND_ORDERS, ("note", "order", "order__status")),
        (_NOTES_AND_ORDERS, ("note__order", "order__status")),
        (_NOTES_AND_ORDERS, ("order", "note__order", "order__status")),
        (_NOTES_ORDERS_AND_PRICES, ("note", "order", "order__status", "order__price")),
        (_NOTES_ORDERS_AND_PRICES, ("note__order", "order__status", "order__price")),
        (_NOTES_ORDERS_AND_PRICES, ("note", "order__status", "order__price")),
        (_ORDERS_PRICES_AND_CUSTOMERS, ("order", "customer", "order__status", "order__price", "customer__region")),
        (_ORDERS_PRICES_AND_CUSTOMERS, ("order__customer", "order__status", "order__price", "customer__region")),
    ),
    ids=lambda value: "-".join(value) if type(value) is tuple else "",
)
def test_same_as_plain_sql(
    engine: EhatEngine,
    it_helpers: IntegrationTestHelpers,
    caplog: pytest.LogCaptureFixture,
    tables_sql: str,
    group_by_names: Sequence[str],
    where: str | None,
    where_sql: str,
) -> None:
    """Compare with SQL that doesn't use a FULL OUTER JOIN."""
    columns = ", ".join(f'"{name}"' for name in group_by_names)
    expected_rows = it_helpers.sql_client.query(
        Template(f"SELECT DISTINCT {columns} FROM ({tables_sql}) r WHERE {where_sql}").substitute(
            schema=it_helpers.source_schema
        )
    ).rows
    if len(expected_rows) == 0:
        pytest.fail("There are no rows to compare")
    _check_rows(engine, it_helpers, caplog, group_by_names, (where,) if where else (), expected_rows)
