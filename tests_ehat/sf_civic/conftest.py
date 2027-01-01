from __future__ import annotations

import logging
from pathlib import Path

import pytest
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.test_helpers.manifest_helpers import ehat_load_manifest_from_json_file

from ehat.engine.ehat_engine import EhatEngine
from ehat_semantic_interfaces.implementations.node_relation import PydanticNodeRelation
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture
from tests_ehat.fixtures.sql_clients.ddl_sql_client import SqlClientWithDDLMethods
from tests_ehat.source_schema_tools import create_tables_listed_in_table_snapshot_repository
from tests_ehat.table_snapshot.table_snapshots import SqlTableSnapshotRepository

logger = logging.getLogger(__name__)

SF_CIVIC_DIRECTORY = Path(__file__).parent


@pytest.fixture(scope="session")
def sf_civic_manifest(ehat_test_configuration: EhatTestConfiguration) -> PydanticSemanticManifest:
    """The definitions in `examples/sf_civic`, reading the tables in the test schema."""
    manifest = ehat_load_manifest_from_json_file(SF_CIVIC_DIRECTORY / "semantic_manifest.json", apply_transforms=True)
    for item in (*manifest.semantic_models, *manifest.project_configuration.time_spines):
        item.node_relation = PydanticNodeRelation(
            alias=item.node_relation.alias, schema_name=ehat_test_configuration.ehat_source_schema
        )
    return manifest


@pytest.fixture(scope="session")
def sf_civic_engine(
    ehat_test_configuration: EhatTestConfiguration,
    ddl_sql_client: SqlClientWithDDLMethods,
    sf_civic_manifest: PydanticSemanticManifest,
) -> EhatEngine:
    """An engine for the SF Civic definitions, with the made-up rows in `tables/` loaded."""
    create_tables_listed_in_table_snapshot_repository(
        ddl_sql_client=ddl_sql_client,
        schema_name=ehat_test_configuration.ehat_source_schema,
        table_snapshot_repository=SqlTableSnapshotRepository(SF_CIVIC_DIRECTORY / "tables"),
    )
    return EhatEngineTestFixture.from_parameters(ddl_sql_client, sf_civic_manifest).ehat_engine
