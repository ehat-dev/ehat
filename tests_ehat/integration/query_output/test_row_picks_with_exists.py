"""Tests `pick_one` together with dimensions that are defined with `EXISTS`, and with `EACH`.

The orders and shipments are the ones in `test_row_picks.py`. With the tables in `_TABLES`:

    order  amount  tags               shipments (ID, is damaged), the latest one is the last one
    1      10      gift, gift, sale   (11, TRUE) (12, FALSE)
    2      20      sale               (13, FALSE) (14, TRUE)
    3      40      gift               (15, TRUE) (16, FALSE)
    4      80
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence

import pytest
from ehat_semantics.errors.error_classes import (
    InvalidQueryException,
    InvalidSemanticModelError,
    SemanticManifestConfigurationError,
    UnableToSatisfyQueryError,
)

from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from ehat.protocols.sql_client import SqlClient
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from tests_ehat.integration.query_output.test_exists_dimensions import fail_if_an_optimizer_fails  # noqa: F401
from tests_ehat.integration.query_output.test_row_picks import (
    _UNTIL_DAY_4,
    _YAML,
    _check_rows,
    _create_engine,
    _query,
    _Row,
)
from tests_ehat.integration.query_output.test_row_picks import schema as schema_without_exists  # noqa: F401

logger = logging.getLogger(__name__)

# Shipment 11 has two damages, which must not repeat it.
_TABLES: Mapping[str, str] = {
    "damages": "(damage_id, shipment_id, kind) AS (VALUES "
    "(1, 11, 'dent'), (2, 11, 'dent'), (3, 14, 'dent'), (4, 15, 'scratch'))",
    "order_tags": "(tag_id, order_id, tag_name) AS (VALUES "
    "(1, 1, 'gift'), (2, 1, 'gift'), (3, 1, 'sale'), (4, 2, 'sale'), (5, 3, 'gift'))",
}


def _add_to_yaml(yaml: str, text: str, new_lines: str) -> str:
    """Add lines before the only place that has the text."""
    if yaml.count(text) != 1:
        raise ValueError(f"{text!r} has to be in the YAML once")
    return yaml.replace(text, new_lines + text)


def _create_yaml() -> str:
    yaml = _add_to_yaml(
        _YAML,
        "    - {name: stored_status, type: categorical}\n",
        """    - {name: is_gift, type: categorical, expr: "EXISTS(order__order_tags WHERE tag_name = 'gift')"}
    # The same as the fields with an `EXISTS`, to compare.
    - {name: stored_is_gift, type: categorical, expr: "order_id IN (1, 3)"}
    - {name: stored_is_damaged, type: categorical, expr: "CASE WHEN order_id < 4 THEN order_id = 2 END"}
""",
    )
    yaml = _add_to_yaml(
        yaml,
        "    - {name: is_heavy, type: categorical, expr: weight > 5}\n",
        """    - {name: is_damaged, type: categorical, expr: EXISTS(shipment__damages)}
    - name: state
      type: categorical
      expr: "CASE WHEN EXISTS(shipment__damages WHERE kind = 'dent') THEN 'dented' ELSE status END"
    # Starts with the entity that has `pick_one`.
    - {name: has_sale_tag, type: categorical, expr: "EXISTS(order__order_tags WHERE tag_name = 'sale')"}
""",
    )
    yaml = _add_to_yaml(
        yaml,
        "        - {name: latest, max_by: shipped_at, where: is_heavy}\n",
        """        - {name: latest_damaged, max_by: shipped_at, where: is_damaged}
        - {name: latest_good, max_by: shipped_at, where: "NOT is_damaged AND state <> 'lost'"}
        - {name: damaged_first, max_by: is_damaged}
        - {name: undamaged_first, min_by: is_damaged}
        - {name: last_state, max_by: state}
""",
    )
    yaml = _add_to_yaml(
        yaml,
        "    - {name: city, type: categorical}\n",
        "    - {name: has_bought, type: categorical, expr: EXISTS(user__purchases)}\n",
    )
    return (
        yaml
        + """---
metric:
  name: damaged_revenue
  type: simple
  type_params: {measure: revenue}
  filter: "{{ Dimension('order__latest_shipment__is_damaged') }}"
---
semantic_model:
  name: damages
  node_relation: {schema_name: $schema, alias: pick_damages}
  entities:
    - {name: damage, type: primary, expr: damage_id}
    - {name: shipment, type: foreign, expr: shipment_id}
  dimensions: [{name: kind, type: categorical}]
---
semantic_model:
  name: order_tags
  node_relation: {schema_name: $schema, alias: pick_order_tags}
  entities:
    - {name: tag, type: primary, expr: tag_id}
    - {name: order, type: foreign, expr: order_id}
  dimensions: [{name: tag_name, type: categorical}]
"""
    )


_IS_DAMAGED = "order__latest_shipment__is_damaged"
_IS_DAMAGED_IN_FILTER = f"{{{{ Dimension('{_IS_DAMAGED}') }}}}"
_IS_GIFT_IN_FILTER = "{{ Dimension('order__is_gift') }}"
_TAG = "EACH(order__order_tags.tag_name)"


@pytest.fixture(scope="module")
def schema(sql_client: SqlClient, schema_without_exists: str) -> str:  # noqa: D103, F811
    for name, rows in _TABLES.items():
        table = f"{schema_without_exists}.pick_{name}"
        sql_client.execute(f"DROP TABLE IF EXISTS {table}")
        sql_client.execute(f"CREATE TABLE {table} AS WITH source_rows {rows} SELECT * FROM source_rows")
    return schema_without_exists


@pytest.fixture(scope="module")
def engine(sql_client: SqlClient, schema: str) -> EhatEngine:
    """An engine for the tables in the description of this file."""
    return _create_engine(_create_yaml(), sql_client, schema)


@pytest.mark.parametrize(
    "metric_names, group_by_names, where, expected_rows",
    (
        # It's NULL for order 4, which has no shipment.
        (("revenue",), (_IS_DAMAGED,), (), ((True, 20), (False, 50), (None, 80))),
        (("revenue",), ("order__latest_shipment__state",), (), (("dented", 20), ("delivered", 50), (None, 80))),
        ((), ("order", _IS_DAMAGED), (), ((1, False), (2, True), (3, False), (4, None))),
        (("revenue",), (), (_IS_DAMAGED_IN_FILTER,), ((20,),)),
        (("revenue",), (), (f"NOT {_IS_DAMAGED_IN_FILTER}",), ((50,),)),
        (("revenue",), (), (f"{_IS_DAMAGED_IN_FILTER} IS NULL",), ((80,),)),
        (("damaged_revenue", "revenue"), (), (), ((20, 150),)),
        # Item 5 has no order.
        (("items",), (_IS_DAMAGED,), (), ((True, 1), (False, 2), (None, 2))),
        # The tags of the order, found through the shipment.
        (("revenue",), ("order__latest_shipment__has_sale_tag",), (), ((True, 30), (False, 40), (None, 80))),
        # The latest referral of user 1 is user 3, who bought something. The one of user 2 is user 4, who didn't.
        (
            ("signups",),
            ("user", "user__latest_referral__has_bought", "user__has_bought"),
            (),
            ((1, True, True, 1), (2, False, True, 1), (3, None, True, 1), (4, None, False, 1)),
        ),
    ),
)
def test_field_of_picked_row(
    engine: EhatEngine,
    sql_client: SqlClient,
    metric_names: Sequence[str],
    group_by_names: Sequence[str],
    where: Sequence[str],
    expected_rows: Sequence[_Row],
) -> None:
    """A field of a picked row can be defined with an `EXISTS`."""
    _check_rows(_query(engine, sql_client, metric_names, group_by_names, where), expected_rows)


@pytest.mark.parametrize(
    "pick_name, expected_rows",
    (
        ("latest_damaged", ((1, 11, True), (2, 14, True), (3, 15, True), (4, None, None))),
        ("latest_good", ((1, 12, False), (2, 13, False), (3, 16, False), (4, None, None))),
        ("damaged_first", ((1, 11, True), (2, 14, True), (3, 15, True), (4, None, None))),
        ("undamaged_first", ((1, 12, False), (2, 13, False), (3, 16, False), (4, None, None))),
        # The states are dented, delivered / delivered, dented / pending, delivered.
        ("last_state", ((1, 11, True), (2, 14, True), (3, 15, True), (4, None, None))),
    ),
)
def test_field_decides_which_row_is_picked(
    engine: EhatEngine, sql_client: SqlClient, pick_name: str, expected_rows: Sequence[_Row]
) -> None:
    """A field with an `EXISTS` can be used in `where`, `max_by` and `min_by`, also if the query doesn't have it."""
    shipment_name = f"order__{pick_name}__shipment"
    _check_rows(_query(engine, sql_client, (), ("order", shipment_name)), [row[:2] for row in expected_rows])
    _check_rows(
        _query(engine, sql_client, (), ("order", shipment_name, f"order__{pick_name}__is_damaged")), expected_rows
    )


@pytest.mark.parametrize(
    "metric_names, group_by_names, where, expected_rows",
    (
        # Order 1 is in the rows for `gift` and `sale`.
        (
            ("revenue",),
            ("order__is_gift", _IS_DAMAGED, _TAG),
            (),
            (
                *((True, False, "gift", 50), (True, False, "sale", 10)),
                *((False, True, "sale", 20), (False, None, None, 80)),
            ),
        ),
        (
            ("revenue",),
            ("order__is_gift", _IS_DAMAGED, _TAG),
            (f"{_IS_GIFT_IN_FILTER} OR {_IS_DAMAGED_IN_FILTER}",),
            ((True, False, "gift", 50), (True, False, "sale", 10), (False, True, "sale", 20)),
        ),
        (("revenue",), (_TAG,), (f"NOT {_IS_DAMAGED_IN_FILTER}", _IS_GIFT_IN_FILTER), (("gift", 50), ("sale", 10))),
        (("revenue",), (_TAG,), ("{{ Dimension('order__latest_shipment__status') }} = 'lost'",), (("sale", 20),)),
        # A filter on all shipments and one on the latest one. Orders 1 to 3 had a damage.
        (
            ("revenue", "items"),
            (_TAG, "order__latest_shipment__status"),
            ("EXISTS(order__shipments WHERE is_damaged)", f"NOT {_IS_DAMAGED_IN_FILTER}"),
            (("gift", "delivered", 50, 2), ("sale", "delivered", 10, 2)),
        ),
        # Groups from the same table as the picked row. Only order 2 had a shipment without damage before the latest one.
        (
            ("revenue",),
            ("EACH(order__shipments.is_damaged)", _IS_DAMAGED, "order__is_gift"),
            (),
            (
                *((True, False, True, 50), (False, False, True, 50)),
                *((True, True, False, 20), (False, True, False, 20), (None, None, False, 80)),
            ),
        ),
        (
            ("damaged_revenue", "revenue", "average_amount"),
            ("order__is_gift", _TAG),
            (),
            (
                *((True, "gift", None, 50, 25), (True, "sale", None, 10, 10)),
                *((False, "sale", 20, 20, 20), (False, None, None, 80, 80)),
            ),
        ),
    ),
)
def test_gifts_picked_rows_and_each(
    engine: EhatEngine,
    sql_client: SqlClient,
    metric_names: Sequence[str],
    group_by_names: Sequence[str],
    where: Sequence[str],
    expected_rows: Sequence[_Row],
) -> None:
    """A dimension with an `EXISTS`, a field of a picked row and `EACH` can be in one query."""
    _check_rows(_query(engine, sql_client, metric_names, group_by_names, where), expected_rows)


@pytest.mark.parametrize(
    "where",
    ("NOT $damaged", "$gift OR $damaged", "$damaged OR {{ TimeDimension('metric_time', 'day') }} = '2020-01-03'"),
    ids=("not_damaged", "gift_or_damaged", "damaged_or_day_3"),
)
@pytest.mark.parametrize(
    "metric_names",
    (
        ("latest_revenue",),
        ("revenue_to_date",),
        ("revenue_last_2_days",),
        ("revenue_change",),
        ("daily_orders", "revenue"),
        ("previous_daily_orders",),
        ("ship_rate",),
    ),
    ids=lambda metric_names: "+".join(metric_names),
)
def test_same_as_stored_values(
    engine: EhatEngine, sql_client: SqlClient, metric_names: Sequence[str], where: str
) -> None:
    """The result has to be the same as with normal dimensions of the orders."""

    def run(damaged: str, gift: str) -> Sequence[_Row]:
        filter_sql = where.replace("$damaged", f"{{{{ Dimension('{damaged}') }}}}").replace(
            "$gift", f"{{{{ Dimension('{gift}') }}}}"
        )
        try:
            return _query(
                engine, sql_client, metric_names, ("metric_time__day", damaged, gift, _TAG), (filter_sql, _UNTIL_DAY_4)
            )
        except UnableToSatisfyQueryError:
            return (("not supported",),)

    expected_rows = run("order__stored_is_damaged", "order__stored_is_gift")
    if len(expected_rows) == 0:
        pytest.fail("There are no rows to compare")
    _check_rows(run(_IS_DAMAGED, "order__is_gift"), expected_rows)


def test_other_tables_are_only_read_for_queries_that_need_them(engine: EhatEngine) -> None:
    """The damages are left out if nothing uses them. A pick that depends on them always needs them."""
    for group_by_name, expected_count in (
        ("order__latest_shipment__status", 0),
        (_IS_DAMAGED, 1),
        ("order__latest_damaged__status", 1),
        ("order__damaged_first__status", 1),
        ("order__status", 0),
    ):
        for level in (SqlOptimizationLevel.O2, SqlOptimizationLevel.O5):
            sql = engine.explain(
                EhatQueryRequest.create(
                    metric_names=("revenue",), group_by_names=(group_by_name,), sql_optimization_level=level
                )
            ).sql_statement.sql
            if sql.count(".pick_damages") != expected_count or ".pick_order_tags" in sql:
                pytest.fail(f"Expected to read the damages {expected_count} times for {group_by_name} in\n{sql}")


def test_queried_models(engine: EhatEngine) -> None:
    """Includes the models that are read to pick the row."""
    for group_by_name, expected_models in (
        ("order__latest_shipment__status", ["orders", "shipments"]),
        (_IS_DAMAGED, ["damages", "orders", "shipments"]),
        ("order__latest_damaged__status", ["damages", "orders", "shipments"]),
        ("order__damaged_first__status", ["damages", "orders", "shipments"]),
    ):
        models = engine._query_parser.parse_and_validate_query(
            metric_names=("revenue",), group_by_names=(group_by_name,)
        ).queried_semantic_models
        if [model.semantic_model_name for model in models] != expected_models:
            pytest.fail(f"Expected {expected_models} for {group_by_name}, got {models}")


@pytest.mark.parametrize(
    "group_by_name, where, message",
    (
        (
            "EACH(order__latest_shipment.status)",
            (),
            "`order__latest_shipment` is one row, so its fields can be used in a query without EACH, such as "
            "`order__latest_shipment__status`.",
        ),
        # A field that it doesn't have.
        ("EACH(order__latest_shipment.sttaus)", (), "without EACH, such as `order__latest_shipment__status`."),
        (
            "order",
            ("EACH(order__latest_shipment.carrier) = 'fast'",),
            "without EACH, such as {{ Dimension('order__latest_shipment__carrier') }}.",
        ),
        (
            "order",
            ("EXISTS (SELECT 1 FROM order__latest_shipment WHERE status = 'lost')",),
            "without EXISTS, such as {{ Dimension('order__latest_shipment__status') }}.",
        ),
        (
            "order__shipments__carrier",
            (),
            "EACH(order__shipments.carrier) Or use the value of one row: `order__latest_shipment__carrier`, ",
        ),
    ),
)
def test_invalid_queries(engine: EhatEngine, group_by_name: str, where: Sequence[str], message: str) -> None:
    """The errors say what to write instead."""
    with pytest.raises(InvalidQueryException) as exception_info:
        engine.explain(
            EhatQueryRequest.create(metric_names=("revenue",), group_by_names=(group_by_name,), where_constraints=where)
        )
    if message not in re.sub(r"\s+", " ", str(exception_info.value)):
        pytest.fail(f"Expected {message!r} in {exception_info.value}")


def test_picked_row_in_a_definition(sql_client: SqlClient, schema: str) -> None:
    """The `expr` of a dimension can't use a picked row."""
    yaml = _create_yaml().replace("EXISTS(order__order_tags WHERE tag_name = 'gift')", "EXISTS(order__latest_shipment)")
    with pytest.raises(SemanticManifestConfigurationError, match="`is_gift`(.|\n)*`order__latest_shipment` is one row"):
        _create_engine(yaml, sql_client, schema)


def test_exists_in_condition(sql_client: SqlClient, schema: str) -> None:
    """The `where` of `pick_one` can only have an `EXISTS` through a dimension."""
    for condition in ("EXISTS(shipment__damages)", "is_heavy AND NOT exists (shipment__damages WHERE kind = 'dent')"):
        yaml = _create_yaml().replace("where: is_damaged}", f'where: "{condition}"}}')
        with pytest.raises(
            InvalidSemanticModelError, match="To use an EXISTS, define a categorical dimension with it in `shipments`"
        ):
            _create_engine(yaml, sql_client, schema)
