from __future__ import annotations

import pytest
from _pytest.fixtures import FixtureRequest
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from ehat_semantics.specs.dunder_column_association_resolver import DunderColumnAssociationResolver
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.test_helpers.time_helpers import ConfigurableTimeSource

from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from ehat.protocols.sql_client import SqlClient
from ehat_semantic_interfaces.test_utils import as_datetime
from tests_ehat.integration.conftest import IntegrationTestHelpers
from tests_ehat.snapshot_utils import (
    assert_sql_snapshot_equal,
)


@pytest.mark.sql_engine_snapshot
def test_render_query(  # noqa: D103
    request: FixtureRequest, ehat_test_configuration: EhatTestConfiguration, it_helpers: IntegrationTestHelpers
) -> None:
    result = it_helpers.ehat_engine.explain(
        EhatQueryRequest.create(
            metric_names=["bookings"],
            group_by_names=["metric_time"],
        )
    )

    assert_sql_snapshot_equal(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        snapshot_id="query0",
        sql=result.sql_statement.sql,
        sql_engine=it_helpers.sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_id_enumeration(  # noqa: D103
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    simple_semantic_manifest_lookup: SemanticManifestLookup,
    sql_client: SqlClient,
) -> None:
    ehat_engine = EhatEngine(
        semantic_manifest_lookup=simple_semantic_manifest_lookup,
        sql_client=sql_client,
        column_association_resolver=DunderColumnAssociationResolver(),
        time_source=ConfigurableTimeSource(as_datetime("2020-01-01")),
        consistent_id_enumeration=True,
    )

    result = ehat_engine.explain(
        EhatQueryRequest.create(
            metric_names=["bookings", "listings"],
            group_by_names=["metric_time"],
        )
    )

    assert_sql_snapshot_equal(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        snapshot_id="query",
        sql=result.sql_statement.sql,
        sql_engine=sql_client.sql_engine_type,
    )

    # The resulting snapshot should be the same since ehat_engine was created with consistent_id_enumeration=True
    result = ehat_engine.explain(
        EhatQueryRequest.create(
            metric_names=["bookings", "listings"],
            group_by_names=["metric_time"],
        )
    )

    assert_sql_snapshot_equal(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        snapshot_id="query",
        sql=result.sql_statement.sql,
        sql_engine=sql_client.sql_engine_type,
    )
