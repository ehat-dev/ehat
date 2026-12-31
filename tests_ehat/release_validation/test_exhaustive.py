from __future__ import annotations

import logging
from pathlib import Path

import pytest
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from varname import nameof

from ehat.protocols.sql_client import SqlClient
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from tests_ehat.fixtures.sql_clients.ddl_sql_client import SqlClientWithDDLMethods
from tests_ehat.release_validation.explain_runner import ExplainQueryStatus
from tests_ehat.release_validation.explain_tester import DuckDbExplainTester
from tests_ehat.release_validation.manifest_setup.manifest_setup import (
    InternalManifestSetupSource,
)
from tests_ehat.release_validation.request_generation.exhaustive import ExhaustiveQueryGenerator
from tests_ehat.table_snapshot.table_snapshots import (
    SqlTableSnapshotRepository,
)

logger = logging.getLogger(__name__)


@pytest.mark.skip("This test revealed a failure case.")
@pytest.mark.duckdb_only
def test_explain_metric_and_group_by_item_pairs(
    ehat_test_configuration: EhatTestConfiguration,
    ddl_sql_client: SqlClientWithDDLMethods,
    sql_client: SqlClient,
    simple_semantic_manifest: PydanticSemanticManifest,
    source_table_snapshot_repository: SqlTableSnapshotRepository,
    tmp_path: Path,
) -> None:
    """Test all possible queries with a single metric and a single group-by item."""
    explain_tester = DuckDbExplainTester(
        manifest_setup_source=InternalManifestSetupSource(
            manifest_name=nameof(simple_semantic_manifest),
            semantic_manifest=simple_semantic_manifest,
            schema_name="default_schema",
            table_snapshots=source_table_snapshot_repository.table_snapshots,
        ),
        result_file_directory=tmp_path,
        request_generator=ExhaustiveQueryGenerator(metric_chunk_size=1, group_by_item_chunk_size=1),
    )
    results = explain_tester.run()
    assert all(result.status is ExplainQueryStatus.PASS for result in results)
