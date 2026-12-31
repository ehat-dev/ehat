from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import pytest
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from ehat_semantics.specs.dunder_column_association_resolver import DunderColumnAssociationResolver
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.test_helpers.time_helpers import ConfigurableTimeSource
from ehat_semantics.time.time_spine_source import TimeSpineSource

from ehat.engine.ehat_engine import EhatEngine
from ehat.protocols.sql_client import SqlClient
from ehat_semantic_interfaces.test_utils import as_datetime
from ehat_semantic_interfaces.type_enums.time_granularity import TimeGranularity


@dataclass(frozen=True)
class IntegrationTestHelpers:
    """Holds common objects used for many integration tests."""

    ehat_engine: EhatEngine
    ehat_system_schema: str
    source_schema: str
    sql_client: SqlClient


@pytest.fixture
def it_helpers(  # noqa: D103
    sql_client: SqlClient,
    create_source_tables: bool,
    simple_semantic_manifest_lookup: SemanticManifestLookup,
    time_spine_sources: Mapping[TimeGranularity, TimeSpineSource],
    ehat_test_configuration: EhatTestConfiguration,
) -> IntegrationTestHelpers:
    return IntegrationTestHelpers(
        ehat_engine=EhatEngine(
            semantic_manifest_lookup=simple_semantic_manifest_lookup,
            sql_client=sql_client,
            column_association_resolver=DunderColumnAssociationResolver(),
            time_source=ConfigurableTimeSource(as_datetime("2020-01-01")),
        ),
        ehat_system_schema=ehat_test_configuration.ehat_system_schema,
        source_schema=ehat_test_configuration.ehat_source_schema,
        sql_client=sql_client,
    )


@pytest.fixture
def scd_it_helpers(  # noqa: D103
    sql_client: SqlClient,
    create_source_tables: bool,
    scd_semantic_manifest_lookup: SemanticManifestLookup,
    time_spine_sources: Mapping[TimeGranularity, TimeSpineSource],
    ehat_test_configuration: EhatTestConfiguration,
) -> IntegrationTestHelpers:
    return IntegrationTestHelpers(
        ehat_engine=EhatEngine(
            semantic_manifest_lookup=scd_semantic_manifest_lookup,
            sql_client=sql_client,
            column_association_resolver=DunderColumnAssociationResolver(),
            time_source=ConfigurableTimeSource(as_datetime("2020-01-01")),
        ),
        ehat_system_schema=ehat_test_configuration.ehat_system_schema,
        source_schema=ehat_test_configuration.ehat_source_schema,
        sql_client=sql_client,
    )


@pytest.fixture
def name_edge_case_it_helpers(  # noqa: D103
    sql_client: SqlClient,
    create_source_tables: bool,
    name_edge_case_manifest: SemanticManifestLookup,
    time_spine_sources: Mapping[TimeGranularity, TimeSpineSource],
    ehat_test_configuration: EhatTestConfiguration,
) -> IntegrationTestHelpers:
    return IntegrationTestHelpers(
        ehat_engine=EhatEngine(
            semantic_manifest_lookup=name_edge_case_manifest,
            sql_client=sql_client,
            column_association_resolver=DunderColumnAssociationResolver(),
            time_source=ConfigurableTimeSource(as_datetime("2020-01-01")),
        ),
        ehat_system_schema=ehat_test_configuration.ehat_system_schema,
        source_schema=ehat_test_configuration.ehat_source_schema,
        sql_client=sql_client,
    )
