"""Tests `EXISTS(...)` in filters for models that link to the same entity more than once."""

from __future__ import annotations

import logging
import textwrap

import pytest
from ehat_semantics.errors.error_classes import InvalidQueryException
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration

from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from ehat.protocols.sql_client import SqlClient
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from ehat_semantic_interfaces.parsing.dir_to_model import parse_yaml_files_to_validation_ready_semantic_manifest
from ehat_semantic_interfaces.parsing.objects import YamlConfigFile
from ehat_semantic_interfaces.validations.semantic_manifest_validator import SemanticManifestValidator
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.duckdb_only

# User 1 invited users 2 and 3. User 1 sold something to user 2, and user 2 sold something to user 3.
_TABLES = {
    "users": "(user_id, inviter_id, balance) AS (VALUES (1, NULL, 10), (2, 1, 20), (3, 1, 40))",
    "sales": "(sale_id, buyer_id, seller_id, item) AS (VALUES (1, 2, 1, 'book'), (2, 3, 2, 'lamp'))",
    "notes": "(note_id, user_id, color) AS (VALUES (1, 1, 'red'), (2, 1, 'red'), (3, 2, 'blue'))",
}
_YAML = """
project_configuration:
  time_spines:
    - node_relation: {alias: mf_time_spine, schema_name: $schema}
      primary_column: {name: ds, time_granularity: day}
---
semantic_model:
  name: users
  node_relation: {schema_name: $schema, alias: exists_role_users}
  defaults: {agg_time_dimension: joined_at}
  entities:
    - {name: user, type: primary, expr: user_id}
    - {name: user, role: inviter, type: foreign, expr: inviter_id, related_name: invited_users}
  dimensions:
    - {name: joined_at, type: time, expr: "TIMESTAMP '2020-01-01'", type_params: {time_granularity: day}}
    - {name: balance_group, type: categorical, expr: "CASE WHEN balance > 30 THEN 'high' ELSE 'low' END"}
  measures:
    - {name: balance, agg: sum, create_metric: true}
---
# A role needs another model that has the entity.
semantic_model:
  name: user_details
  node_relation: {schema_name: $schema, alias: exists_role_users}
  entities: [{name: user, type: primary, expr: user_id}]
---
semantic_model:
  name: sales
  node_relation: {schema_name: $schema, alias: exists_role_sales}
  no_default_path_to: [inviter]
  defaults: {agg_time_dimension: sold_at}
  entities:
    - {name: sale, type: primary, expr: sale_id}
    - {name: user, role: buyer, type: foreign, expr: buyer_id, related_name: purchases}
    - {name: user, role: seller, type: foreign, expr: seller_id, related_name: sales}
  dimensions:
    - {name: item, type: categorical}
    - {name: sold_at, type: time, expr: "TIMESTAMP '2020-01-01'", type_params: {time_granularity: day}}
  measures:
    - {name: sale_count, agg: sum, expr: "1", create_metric: true}
---
semantic_model:
  name: notes
  node_relation: {schema_name: $schema, alias: exists_role_notes}
  entities: [{name: note, type: primary, expr: note_id}, {name: user, type: foreign, expr: user_id}]
  dimensions: [{name: color, type: categorical}]
"""


def _create_engine(yaml: str, sql_client: SqlClient, schema: str) -> EhatEngine:
    manifest = parse_yaml_files_to_validation_ready_semantic_manifest(
        [YamlConfigFile(filepath="users.yaml", contents=textwrap.dedent(yaml).replace("$schema", schema))]
    ).semantic_manifest
    SemanticManifestValidator[PydanticSemanticManifest]().checked_validations(manifest)
    return EhatEngineTestFixture.from_parameters(sql_client, manifest).ehat_engine


@pytest.fixture(scope="module")
def engine(
    sql_client: SqlClient, create_source_tables: bool, ehat_test_configuration: EhatTestConfiguration
) -> EhatEngine:
    """An engine for the semantic models above."""
    schema = ehat_test_configuration.ehat_source_schema
    for name, rows in _TABLES.items():
        table = f"{schema}.exists_role_{name}"
        sql_client.execute(f"DROP TABLE IF EXISTS {table}")
        sql_client.execute(f"CREATE TABLE {table} AS WITH source_rows {rows} SELECT * FROM source_rows")
    return _create_engine(_YAML, sql_client, schema)


def _check_value(
    engine: EhatEngine, metric_name: str, where: str, expected_value: int | None, level: SqlOptimizationLevel
) -> None:
    result = engine.query(
        EhatQueryRequest.create(metric_names=(metric_name,), where_constraints=(where,), sql_optimization_level=level)
    ).result_df
    if result is None or tuple(result.rows) != ((expected_value,),):
        pytest.fail(f"Expected {expected_value}, got {result}")


@pytest.mark.parametrize("level", (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5))
@pytest.mark.parametrize(
    "metric_name, where, expected_value",
    (
        # User 1 has two red notes.
        ("balance", "EXISTS(user__notes WHERE color = 'red')", 10),
        # The users that were invited by user 1.
        ("balance", "EXISTS(inviter__notes WHERE color = 'red')", 60),
        # The users that bought or sold something.
        ("balance", "EXISTS(user__purchases)", 60),
        ("balance", "EXISTS(user__sales)", 30),
        ("balance", "EXISTS(user__sales WHERE item = 'lamp')", 20),
        ("balance", "EXISTS(user__purchases) AND EXISTS(user__sales)", 20),
        # The users that invited someone, and the ones where the inviter bought something.
        ("balance", "EXISTS(user__invited_users WHERE balance_group = 'high')", 10),
        ("balance", "EXISTS(inviter__purchases)", None),
        # The other entity of a sale is one of its fields.
        ("balance", "EXISTS(user__sales WHERE buyer = 3)", 20),
        # One link further.
        ("balance", "EXISTS(user__sales WHERE buyer__balance_group = 'high')", 20),
        ("sale_count", "EXISTS(buyer__notes WHERE color = 'blue')", 1),
        ("sale_count", "EXISTS(seller__notes)", 2),
        ("sale_count", "EXISTS(buyer__sales)", 1),
        # Through the link from a user to another one. User 1 invited both buyers, and the buyers didn't invite anyone.
        ("sale_count", "EXISTS(buyer__invited_users)", None),
        ("sale_count", "EXISTS(buyer__inviter__invited_users)", 2),
        ("sale_count", "EXISTS(buyer__inviter__notes WHERE color = 'red')", 2),
    ),
)
def test_roles(
    engine: EhatEngine, metric_name: str, where: str, expected_value: int | None, level: SqlOptimizationLevel
) -> None:
    """The entity in the name has the role in the metric's model, and the `related_name` has the role in the other one."""
    _check_value(engine, metric_name, where, expected_value, level)


def test_two_links_with_the_same_name(
    sql_client: SqlClient, create_source_tables: bool, ehat_test_configuration: EhatTestConfiguration
) -> None:
    """Without a `related_name`, both the buyer and the seller have a collection with the name of the model."""
    yaml = _YAML.replace(", related_name: purchases", "").replace(", related_name: sales", "")
    engine = _create_engine(yaml, sql_client, ehat_test_configuration.ehat_source_schema)
    with pytest.raises(
        InvalidQueryException,
        match="`user__sales` isn't clear(.|\n)*`buyer` in `sales` and `seller` in `sales`(.|\n)*different `related_name`",
    ):
        engine.explain(EhatQueryRequest.create(metric_names=("balance",), where_constraints=("EXISTS(user__sales)",)))
    names = [collection.dunder_name for collection in engine.list_collections(["balance"])]
    if "user__notes" not in names or "user__sales" in names:
        pytest.fail(f"Expected only names that can be used, got {names}")


@pytest.mark.parametrize("level", (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5))
@pytest.mark.parametrize(
    "where, expected_value",
    (
        # Like managers with at least one report. A user isn't one of the users that they invited.
        ("EXISTS(user__users)", 10),
        ("NOT EXISTS(user__users)", 60),
        ("EXISTS(user__users WHERE user = 1)", None),
        # The users with the same inviter, which includes the user.
        ("EXISTS(inviter__users WHERE user = 2)", 60),
        # User 1 mentors user 2, and user 2 mentors user 3.
        ("EXISTS(user__mentored_users)", 30),
        ("EXISTS(user__users WHERE mentor = 2)", 10),
        # Of the two invited users, only user 3 is in the high group. Their mentors are in the low one.
        ("EXISTS(user__users WHERE balance_group = 'high')", 10),
        ("EXISTS(user__users WHERE mentor__balance_group = 'high')", None),
        ("EXISTS(user__users WHERE balance_group = 'high' AND mentor__balance_group = 'low')", 10),
    ),
)
def test_links_to_the_same_model(
    sql_client: SqlClient,
    ehat_test_configuration: EhatTestConfiguration,
    # Creates the tables.
    engine: EhatEngine,
    where: str,
    expected_value: int | None,
    level: SqlOptimizationLevel,
) -> None:
    """The rows of a collection are the ones that link to the user, so a model isn't a collection of itself otherwise.

    The link to the inviter has no `related_name` here, so it has the name of the model.
    """
    yaml = _YAML.replace(
        ", related_name: invited_users}",
        "}\n    - {name: user, role: mentor, type: foreign, expr: user_id - 1, related_name: mentored_users}",
    ).replace("no_default_path_to: [inviter]", "no_default_path_to: [inviter, mentor]")
    engine_with_mentors = _create_engine(yaml, sql_client, ehat_test_configuration.ehat_source_schema)
    _check_value(engine_with_mentors, "balance", where, expected_value, level)


@pytest.mark.parametrize(
    "expr, expected_value", (("COALESCE(inviter_id, user_id)", 10), ("user_id", 70), ("NULLIF(user_id, user_id)", None))
)
def test_row_that_links_to_itself(
    sql_client: SqlClient,
    ehat_test_configuration: EhatTestConfiguration,
    # Creates the tables.
    engine: EhatEngine,
    expr: str,
    expected_value: int | None,
) -> None:
    """As in SQL, a user who is their own inviter has invited someone. The `expr` can leave those out."""
    yaml = _YAML.replace("expr: inviter_id,", f'expr: "{expr}",')
    _check_value(
        _create_engine(yaml, sql_client, ehat_test_configuration.ehat_source_schema),
        "balance",
        "EXISTS(user__invited_users)",
        expected_value,
        SqlOptimizationLevel.O5,
    )
