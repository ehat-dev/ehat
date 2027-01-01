"""Tests filters on a child model together with the role of an entity."""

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
from ehat_semantic_interfaces.validations.validator_helpers import SemanticManifestValidationException
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.duckdb_only

# Accounts 2 and 3 are children of account 1. The red note says that it's about account 1, and the blue one about
# account 2.
_TABLES = {
    "accounts": "(account_id, parent_id, balance) AS (VALUES (1, NULL, 10), (2, 1, 20), (3, 1, 40))",
    "parent_notes": "(note_id, parent_id, color) AS (VALUES (1, 1, 'red'))",
    "account_notes": "(note_id, account_id, size) AS (VALUES (1, 1, 'big'), (2, 1, 'big'), (3, 2, 'small'))",
}
_PARENT = "{name: account, role: parent_account, type: foreign, expr: parent_id}"
_YAML = f"""
project_configuration:
  time_spines:
    - node_relation: {{alias: mf_time_spine, schema_name: $schema}}
      primary_column: {{name: ds, time_granularity: day}}
---
semantic_model:
  name: accounts
  node_relation: {{schema_name: $schema, alias: filter_role_accounts}}
  defaults: {{agg_time_dimension: opened_at}}
  entities: [{{name: account, type: primary, expr: account_id}}, {_PARENT}]
  dimensions: [{{name: opened_at, type: time, expr: "TIMESTAMP '2020-01-01'", type_params: {{time_granularity: day}}}}]
  measures: [{{name: balance, agg: sum, create_metric: true}}]
---
semantic_model:
  name: account_details
  node_relation: {{schema_name: $schema, alias: filter_role_accounts}}
  entities: [{{name: account, type: primary, expr: account_id}}]
---
semantic_model:
  name: parent_notes
  node_relation: {{schema_name: $schema, alias: filter_role_parent_notes}}
  entities: [{{name: parent_note, type: primary, expr: note_id}}, {_PARENT}]
  dimensions: [{{name: color, type: categorical}}]
---
semantic_model:
  name: account_notes
  node_relation: {{schema_name: $schema, alias: filter_role_account_notes}}
  entities: [{{name: account_note, type: primary, expr: note_id}}, {{name: account, type: foreign, expr: account_id}}]
  dimensions: [{{name: size, type: categorical}}]
"""


@pytest.fixture(scope="module")
def engine(
    sql_client: SqlClient, create_source_tables: bool, ehat_test_configuration: EhatTestConfiguration
) -> EhatEngine:
    """An engine for the semantic models above."""
    schema = ehat_test_configuration.ehat_source_schema
    for name, rows in _TABLES.items():
        table = f"{schema}.filter_role_{name}"
        sql_client.execute(f"DROP TABLE IF EXISTS {table}")
        sql_client.execute(f"CREATE TABLE {table} AS WITH source_rows {rows} SELECT * FROM source_rows")
    manifest = _parse_manifest(_YAML, schema)
    SemanticManifestValidator[PydanticSemanticManifest]().checked_validations(manifest)
    return EhatEngineTestFixture.from_parameters(sql_client, manifest).ehat_engine


def _parse_manifest(yaml: str, schema: str) -> PydanticSemanticManifest:
    return parse_yaml_files_to_validation_ready_semantic_manifest(
        [YamlConfigFile(filepath="accounts.yaml", contents=textwrap.dedent(yaml).replace("$schema", schema))]
    ).semantic_manifest


def _request(filter_sql: str, level: SqlOptimizationLevel) -> EhatQueryRequest:
    return EhatQueryRequest.create(
        metric_names=("balance",), where_constraints=(filter_sql,), sql_optimization_level=level
    )


@pytest.mark.parametrize("level", (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5))
def test_filter_by_entity_of_the_row(engine: EhatEngine, level: SqlOptimizationLevel) -> None:
    """Account 1 has two big notes, and its balance is counted once."""
    result = engine.query(_request("{{ Dimension('account__size') }} = 'big'", level)).result_df
    if result is None or tuple(result.rows) != ((10,),):
        pytest.fail(f"Expected the balance of account 1, got {result}")


@pytest.mark.parametrize("level", (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5))
def test_foreign_entity_in_both_models(engine: EhatEngine, level: SqlOptimizationLevel) -> None:
    """The red note is about account 1. It isn't about accounts 2 and 3, which have the same `parent_account`."""
    with pytest.raises(InvalidQueryException):
        engine.explain(_request("{{ Dimension('parent_account__color') }} = 'red'", level))


@pytest.mark.parametrize("level", (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5))
def test_role_with_the_name_of_another_entity(
    engine: EhatEngine,
    sql_client: SqlClient,
    ehat_test_configuration: EhatTestConfiguration,
    level: SqlOptimizationLevel,
) -> None:
    """The `account` of a note is the `next_account` of an account here, so the two can't be compared by name.

    Validation rejects this manifest, but the engine can be used without it. A wrong result would be worse than an error.
    """
    yaml = _YAML
    for old, new in (
        (
            "{name: account, type: primary, expr: account_id}, {name: account, role",
            "{name: account, type: primary, expr: account_id}, "
            "{name: next_account, type: unique, expr: account_id + 1}, {name: account, role",
        ),
        (
            "{name: account, type: foreign, expr: account_id}",
            "{name: next_account, role: account, type: foreign, expr: account_id}",
        ),
    ):
        if yaml.count(old) != 1:
            pytest.fail(f"Expected to find this once: {old}")
        yaml = yaml.replace(old, new)
    manifest = _parse_manifest(yaml, ehat_test_configuration.ehat_source_schema)
    with pytest.raises(SemanticManifestValidationException, match="account"):
        SemanticManifestValidator[PydanticSemanticManifest]().checked_validations(manifest)

    unvalidated_engine = EhatEngineTestFixture.from_parameters(sql_client, manifest).ehat_engine
    with pytest.raises(InvalidQueryException, match="does not match any of the available"):
        unvalidated_engine.query(_request("{{ Dimension('account__size') }} = 'big'", level))
