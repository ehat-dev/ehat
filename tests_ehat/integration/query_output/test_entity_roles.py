"""Tests entities with a role, e.g. orders with a `buyer` and a `seller` that are both a `user`."""
from __future__ import annotations

import logging
import textwrap
from typing import Optional, Sequence, Tuple

import pytest
from ehat_semantics.errors.error_classes import InvalidQueryException
from ehat_semantics.naming.linkable_spec_name import StructuredLinkableSpecName
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration

from ehat.engine.ehat_engine import (
    EhatEngine,
    EhatQueryRequest,
    GroupByOrderByAttribute,
    OutputColumnOrderMode,
)
from ehat.protocols.sql_client import SqlClient
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from ehat_semantic_interfaces.parsing.dir_to_model import parse_yaml_files_to_validation_ready_semantic_manifest
from ehat_semantic_interfaces.parsing.objects import YamlConfigFile
from ehat_semantic_interfaces.validations.semantic_manifest_validator import SemanticManifestValidator
from ehat_semantic_interfaces.validations.validator_helpers import SemanticManifestValidationException
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.duckdb_only

# The buyer and seller of `o1` and `o2` are from different countries, and those of `o3` are from the same one. `o4` has no
# seller. The seller of `o5` isn't in `users`, but is in `profiles`.
_TABLES = {
    "orders": """
        (order_id, ds, buyer_id, seller_id, amount) AS (VALUES
            ('o1', TIMESTAMP '2020-01-01', 'u1', 'u2', 10),
            ('o2', TIMESTAMP '2020-01-01', 'u2', 'u1', 20),
            ('o3', TIMESTAMP '2020-01-02', 'u1', 'u3', 40),
            ('o4', TIMESTAMP '2020-01-02', 'u1', NULL, 80),
            ('o5', TIMESTAMP '2020-01-03', 'u2', 'u9', 160))
    """,
    "users": "(user_id, country, company_id) AS (VALUES ('u1', 'US', 'c1'), ('u2', 'FR', 'c2'), ('u3', 'US', 'c2'))",
    "companies": "(company_id, company_name) AS (VALUES ('c1', 'Acme'), ('c2', 'Beta'))",
    "profiles": "(user_id, tier) AS (VALUES ('u1', 'gold'), ('u2', 'silver'), ('u9', 'bronze'))",
    "user_days": """
        (user_id, ds, level) AS (VALUES
            ('u1', TIMESTAMP '2020-01-01', 'u1_day1'), ('u1', TIMESTAMP '2020-01-02', 'u1_day2'),
            ('u2', TIMESTAMP '2020-01-01', 'u2_day1'), ('u2', TIMESTAMP '2020-01-03', 'u2_day3'),
            ('u3', TIMESTAMP '2020-01-01', 'u3_day1'), ('u3', TIMESTAMP '2020-01-02', 'u3_day2'))
    """,
    # The plans change during the time of the orders.
    "plans": """
        (user_id, plan, valid_from, valid_to) AS (VALUES
            ('u1', 'free', TIMESTAMP '2019-01-01', TIMESTAMP '2020-01-02'),
            ('u1', 'pro', TIMESTAMP '2020-01-02', NULL),
            ('u2', 'basic', TIMESTAMP '2019-01-01', TIMESTAMP '2020-01-03'),
            ('u2', 'max', TIMESTAMP '2020-01-03', NULL))
    """,
    "shipments": """
        (shipment_id, ds, order_id) AS (VALUES
            ('s1', TIMESTAMP '2020-01-05', 'o1'), ('s2', TIMESTAMP '2020-01-05', 'o1'),
            ('s3', TIMESTAMP '2020-01-05', 'o2'), ('s4', TIMESTAMP '2020-01-05', 'o5'))
    """,
    # The `agent_id` is the plain `user` entity.
    "refunds": """
        (refund_id, ds, buyer_id, agent_id, amount) AS (VALUES
            ('r1', TIMESTAMP '2020-01-05', 'u1', 'u2', 1), ('r2', TIMESTAMP '2020-01-05', 'u2', 'u2', 2),
            ('r3', TIMESTAMP '2020-01-05', 'u2', 'u3', 4))
    """,
    "visits": """
        (visit_id, ds, buyer_id, company) AS (VALUES
            ('v1', TIMESTAMP '2020-01-01', 'u1', 'c1'), ('v2', TIMESTAMP '2020-01-02', 'u2', 'c2'),
            ('v3', TIMESTAMP '2020-01-01', 'u3', 'c1'))
    """,
}

_DS = "{name: ds, type: time, type_params: {time_granularity: day}}"
_PARTITION = "{name: ds_partitioned, type: time, is_partition: true, expr: ds, type_params: {time_granularity: day}}"

_ORDERS_AND_USERS_YAML = f"""\
semantic_model:
  name: orders
  node_relation: {{schema_name: $source_schema, alias: entity_role_orders}}
  no_default_path_to: [company]
  defaults: {{agg_time_dimension: ds}}
  entities:
    - {{name: order, type: primary, expr: order_id}}
    - {{name: user, role: buyer, type: foreign, expr: buyer_id}}
    - {{name: user, role: seller, type: foreign, expr: seller_id}}
  dimensions: [{_DS}, {_PARTITION}]
  measures:
    - {{name: order_total, agg: sum, expr: amount, create_metric: true}}
    - {{name: order_count, agg: sum, expr: "1", create_metric: true}}
---
semantic_model:
  name: users
  node_relation: {{schema_name: $source_schema, alias: entity_role_users}}
  entities: [{{name: user, type: primary, expr: user_id}}, {{name: company, type: foreign, expr: company_id}}]
  dimensions: [{{name: country, type: categorical}}]
---
semantic_model:
  name: companies
  node_relation: {{schema_name: $source_schema, alias: entity_role_companies}}
  entities: [{{name: company, type: primary, expr: company_id}}]
  dimensions: [{{name: company_name, type: categorical}}]
---
project_configuration:
  time_spines:
    - node_relation: {{schema_name: $source_schema, alias: mf_time_spine}}
      primary_column: {{name: ds, time_granularity: day}}
"""

_REFUNDS_YAML = f"""\
semantic_model:
  name: refunds
  node_relation: {{schema_name: $source_schema, alias: entity_role_refunds}}
  no_default_path_to: [company]
  defaults: {{agg_time_dimension: ds}}
  entities:
    - {{name: refund, type: primary, expr: refund_id}}
    - {{name: user, role: buyer, type: foreign, expr: buyer_id}}
    - {{name: user, type: foreign, expr: agent_id}}
  dimensions: [{_DS}]
  measures: [{{name: refund_total, agg: sum, expr: amount, create_metric: true}}]
"""

_OTHER_TABLES_YAML = f"""\
semantic_model:
  name: profiles
  node_relation: {{schema_name: $source_schema, alias: entity_role_profiles}}
  entities: [{{name: profile, type: primary, expr: user_id}}, {{name: user, type: unique, expr: user_id}}]
  dimensions: [{{name: tier, type: categorical}}]
---
semantic_model:
  name: user_days
  node_relation: {{schema_name: $source_schema, alias: entity_role_user_days}}
  entities: [{{name: user, type: primary, expr: user_id}}]
  dimensions: [{{name: level, type: categorical}}, {_PARTITION}]
---
semantic_model:
  name: plans
  node_relation: {{schema_name: $source_schema, alias: entity_role_plans}}
  primary_entity: user_plan
  entities: [{{name: user, type: natural, expr: user_id}}]
  dimensions:
    - {{name: plan, type: categorical}}
    - name: valid_from
      type: time
      type_params: {{time_granularity: day, validity_params: {{is_start: true}}}}
    - name: valid_to
      type: time
      type_params: {{time_granularity: day, validity_params: {{is_end: true}}}}
---
semantic_model:
  name: shipments
  node_relation: {{schema_name: $source_schema, alias: entity_role_shipments}}
  defaults: {{agg_time_dimension: ds}}
  entities: [{{name: shipment, type: primary, expr: shipment_id}}, {{name: order, type: foreign, expr: order_id}}]
  dimensions: [{_DS}]
  measures: [{{name: shipment_count, agg: sum, expr: "1", create_metric: true}}]
---
semantic_model:
  name: visits
  node_relation: {{schema_name: $source_schema, alias: entity_role_visits}}
  no_default_path_to: [company]
  defaults: {{agg_time_dimension: ds}}
  entities:
    - {{name: visit, type: primary, expr: visit_id}}
    - {{name: user, role: buyer, type: foreign, expr: buyer_id}}
    - {{name: company, role: sponsor, type: foreign}}
  dimensions: [{_DS}]
  measures: [{{name: visit_count, agg: sum, expr: "1", create_metric: true}}]
---
metric:
  name: orders_after_visit
  type: conversion
  type_params:
    conversion_type_params:
      base_measure: visit_count
      conversion_measure: order_count
      entity: buyer
      calculation: conversions
---
metric:
  name: us_buyer_total
  type: simple
  type_params: {{measure: order_total}}
  filter: "{{{{ Dimension('buyer__country') }}}} = 'US'"
---
metric:
  name: us_seller_total
  type: simple
  type_params: {{measure: order_total}}
  filter: "{{{{ Dimension('seller__country') }}}} = 'US'"
"""


def _create_engine(sql_client: SqlClient, source_schema: str, yaml_documents: Sequence[str]) -> EhatEngine:
    manifest = parse_yaml_files_to_validation_ready_semantic_manifest(
        [
            YamlConfigFile(filepath=f"{i}.yaml", contents=contents.replace("$source_schema", source_schema))
            for i, contents in enumerate(yaml_documents)
        ]
    ).semantic_manifest
    SemanticManifestValidator[PydanticSemanticManifest]().checked_validations(manifest)
    # dbt provides the manifest as JSON.
    manifest = PydanticSemanticManifest.parse_raw(manifest.json())
    return EhatEngineTestFixture.from_parameters(sql_client, manifest).ehat_engine


@pytest.fixture(scope="module")
def source_schema_with_tables(
    sql_client: SqlClient, create_source_tables: bool, ehat_test_configuration: EhatTestConfiguration
) -> str:
    """The schema with the tables above."""
    source_schema = ehat_test_configuration.ehat_source_schema
    for table_name, rows in _TABLES.items():
        table = f"{source_schema}.entity_role_{table_name}"
        sql_client.execute(f"DROP TABLE IF EXISTS {table}")
        sql_client.execute(
            f"CREATE TABLE {table} AS WITH source_rows {textwrap.dedent(rows).strip()} SELECT * FROM source_rows"
        )
    return source_schema


@pytest.fixture(scope="module")
def entity_role_engine(sql_client: SqlClient, source_schema_with_tables: str) -> EhatEngine:
    """An engine for all semantic models above."""
    # The profiles are in the other tables, and both the buyer and the seller have one.
    orders_yaml, refunds_yaml = (
        yaml.replace("no_default_path_to: [company]", "no_default_path_to: [company, profile]")
        for yaml in (_ORDERS_AND_USERS_YAML, _REFUNDS_YAML)
    )
    return _create_engine(sql_client, source_schema_with_tables, (orders_yaml, refunds_yaml, _OTHER_TABLES_YAML))


_Row = Tuple[Optional[str | int], ...]


def _check_rows(
    engine: EhatEngine,
    metric_names: Tuple[str, ...],
    group_by_names: Tuple[str, ...],
    expected_rows: Tuple[_Row, ...],
    where_constraints: Tuple[str, ...] = (),
) -> None:
    for level in (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5):
        result = engine.query(
            EhatQueryRequest.create(
                metric_names=metric_names,
                group_by_names=group_by_names,
                where_constraints=where_constraints,
                sql_optimization_level=level,
                output_column_order_mode=OutputColumnOrderMode.INPUT_ORDER,
            )
        ).result_df
        if result is None or sorted(result.rows, key=str) != sorted(expected_rows, key=str):
            pytest.fail(f"With {level}, expected {expected_rows}, got {result and result.rows}")
        if tuple(result.column_names) != group_by_names + metric_names:
            pytest.fail(f"With {level}, got columns {result.column_names}")


@pytest.mark.parametrize(
    "metric_names, group_by_names, expected_rows",
    (
        pytest.param(
            ("order_total",),
            ("buyer__country", "seller__country"),
            (("US", "FR", 10), ("FR", "US", 20), ("US", "US", 40), ("US", None, 80), ("FR", None, 160)),
            id="same_dimension_for_both",
        ),
        pytest.param(
            ("order_total",),
            ("buyer", "seller"),
            (("u1", "u2", 10), ("u2", "u1", 20), ("u1", "u3", 40), ("u1", None, 80), ("u2", "u9", 160)),
            id="entities",
        ),
        pytest.param(
            ("order_total",),
            ("buyer__company__company_name", "seller__company__company_name"),
            (("Acme", "Beta", 50), ("Beta", "Acme", 20), ("Acme", None, 80), ("Beta", None, 160)),
            id="first_of_two_joins",
        ),
        pytest.param(
            ("shipment_count",),
            ("order__buyer__country", "order__seller__country"),
            (("US", "FR", 2), ("FR", "US", 1), ("FR", None, 1)),
            id="second_of_two_joins",
        ),
        # `profiles` does have a row for the seller of the last order.
        pytest.param(
            ("order_total",),
            ("buyer__country", "seller__tier"),
            (("US", "silver", 10), ("FR", "gold", 20), ("US", None, 120), ("FR", "bronze", 160)),
            id="different_tables_with_the_entity",
        ),
        pytest.param(
            ("order_total",),
            ("buyer__level", "seller__level"),
            (
                ("u1_day1", "u2_day1", 10),
                ("u2_day1", "u1_day1", 20),
                ("u1_day2", "u3_day2", 40),
                ("u1_day2", None, 80),
                ("u2_day3", None, 160),
            ),
            id="partitions",
        ),
        pytest.param(
            ("order_total",),
            ("buyer__plan", "seller__plan"),
            (("free", "basic", 10), ("basic", "free", 20), ("pro", None, 120), ("max", None, 160)),
            id="validity_windows",
        ),
        pytest.param(
            ("order_total", "refund_total"),
            ("buyer__country",),
            (("US", 130, 1), ("FR", 180, 6)),
            id="metrics_from_different_tables",
        ),
        pytest.param(
            ("us_buyer_total", "us_seller_total"),
            (),
            ((130, 60),),
            id="metrics_with_filters",
        ),
        pytest.param(
            ("refund_total",),
            ("user__country", "buyer__country"),
            (("FR", "US", 1), ("FR", "FR", 2), ("US", "FR", 4)),
            id="with_plain_entity",
        ),
        # Without an `expr`, the column has the name of the entity and not the role.
        pytest.param(
            ("visit_count",),
            ("sponsor", "sponsor__company_name"),
            (("c1", "Acme", 2), ("c2", "Beta", 1)),
            id="without_expr",
        ),
        # `o2` isn't included since `u2` visited after that.
        pytest.param(
            ("orders_after_visit",),
            ("buyer__country",),
            (("US", 3), ("FR", 1)),
            id="conversion_metric",
        ),
    ),
)
def test_group_by(  # noqa: D103
    entity_role_engine: EhatEngine,
    metric_names: Tuple[str, ...],
    group_by_names: Tuple[str, ...],
    expected_rows: Tuple[_Row, ...],
) -> None:
    _check_rows(entity_role_engine, metric_names, group_by_names, expected_rows)


@pytest.mark.parametrize(
    "group_by_names, where_constraints, expected_rows",
    (
        pytest.param(
            ("buyer__country",),
            ("{{ Dimension('seller__country') }} = 'US'",),
            (("FR", 20), ("US", 40)),
            id="other_entity",
        ),
        # `u1` is the only one with more than 2 orders as a buyer.
        pytest.param(
            ("seller",),
            ("{{ Metric('order_count', group_by=['buyer']) }} > 2",),
            (("u2", 10), ("u3", 40), (None, 80)),
            id="metric",
        ),
        # `u2` is the only buyer with more than 5 in refunds, and `u9` is the only seller with a total of 100 or more.
        pytest.param(
            ("seller",),
            (
                "{{ Metric('refund_total', group_by=['buyer']) }} > 5",
                "{{ Metric('order_total', group_by=['seller']) }} < 100",
            ),
            (("u1", 20),),
            id="metrics_for_both",
        ),
    ),
)
def test_filter(  # noqa: D103
    entity_role_engine: EhatEngine,
    group_by_names: Tuple[str, ...],
    where_constraints: Tuple[str, ...],
    expected_rows: Tuple[_Row, ...],
) -> None:
    _check_rows(entity_role_engine, ("order_total",), group_by_names, expected_rows, where_constraints)


def test_joined_entity_in_group_by(
    sql_client: SqlClient, source_schema_with_tables: str, entity_role_engine: EhatEngine
) -> None:
    """Tests `buyer__user`, which is an element of the joined table like any other.

    It's missing for `u9`, which isn't in that table. When multiple tables have the `user`, it's ambiguous which one is
    meant. That's the same for an entity that is reached without a role.
    """
    _check_rows(
        _create_engine(sql_client, source_schema_with_tables, (_ORDERS_AND_USERS_YAML,)),
        metric_names=("order_total",),
        group_by_names=("buyer__user", "seller__user"),
        expected_rows=(("u1", "u2", 10), ("u2", "u1", 20), ("u1", "u3", 40), ("u1", None, 80), ("u2", None, 160)),
    )
    with pytest.raises(InvalidQueryException, match="multiple matching join paths"):
        entity_role_engine.query(
            EhatQueryRequest.create(metric_names=("order_total",), group_by_names=("buyer__user",))
        )


def test_list_group_bys_is_sorted_by_role(sql_client: SqlClient, source_schema_with_tables: str) -> None:
    """Tests that `buyer` comes before `order`. Sorted by the name of the entity, `user` would be the last one."""
    engine = _create_engine(sql_client, source_schema_with_tables, (_ORDERS_AND_USERS_YAML,))
    for order_by in GroupByOrderByAttribute:
        group_bys = engine.list_group_bys(metric_names=["order_total"], order_by=order_by)
        names = [
            group_by.default_search_and_sort_attribute
            for group_by in group_bys
            if order_by is GroupByOrderByAttribute.DUNDER_NAME
            or (group_by.semantic_model_reference and group_by.semantic_model_reference.semantic_model_name == "orders")
        ]
        if "buyer" not in names or names != sorted(names):
            pytest.fail(f"With {order_by}, got {names}")


@pytest.mark.parametrize(
    "name, expected_result",
    (
        pytest.param("buyer__country", True, id="role"),
        pytest.param("user__country", True, id="entity"),
        pytest.param("order__ds__month", True, id="time_dimension"),
        pytest.param("buyer", True, id="role_itself"),
        # The companies have that dimension, but the buyer is a user.
        pytest.param("buyer__company_name", False, id="dimension_of_another_entity"),
        pytest.param("guest__country", False, id="unknown_role"),
    ),
)
def test_group_by_exists(entity_role_engine: EhatEngine, name: str, expected_result: bool) -> None:  # noqa: D103
    result = entity_role_engine.group_by_exists(StructuredLinkableSpecName.from_name(name, custom_granularity_names=()))
    if result != expected_result:
        pytest.fail(f"Got {result} for {name}")


def test_same_role_for_different_entities(sql_client: SqlClient, source_schema_with_tables: str) -> None:
    """Tests that validation rejects this, as `Metric('refund_total', group_by=['buyer'])` has no clear meaning.

    Otherwise, filtering orders by that metric fails when planning the query, as there is no join for it.
    """
    refunds_yaml = _REFUNDS_YAML.replace("name: user, role: buyer", "name: company, role: buyer")
    with pytest.raises(
        SemanticManifestValidationException,
        match="has the role `buyer`, but in semantic model `refunds` that is the entity `company`",
    ):
        _create_engine(sql_client, source_schema_with_tables, (_ORDERS_AND_USERS_YAML, refunds_yaml))


def test_metric_filter_does_not_replace_joined_table(sql_client: SqlClient, source_schema_with_tables: str) -> None:
    """Tests that `buyer__user` is from `users`, and not from the refunds for each `user` that the filter needs.

    `u1` is a buyer, but never the `user` of a refund.
    """
    _check_rows(
        _create_engine(sql_client, source_schema_with_tables, (_ORDERS_AND_USERS_YAML, _REFUNDS_YAML)),
        metric_names=("refund_total",),
        group_by_names=("buyer__user",),
        expected_rows=(("u1", 1), ("u2", 6)),
        where_constraints=("{{ Metric('refund_total', group_by=['user']) }} > 0",),
    )
