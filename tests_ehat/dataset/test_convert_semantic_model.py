from __future__ import annotations

import logging
from typing import Mapping

import pytest
from _pytest.fixtures import FixtureRequest
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.test_helpers.snapshot_helpers import assert_spec_set_snapshot_equal

from ehat.protocols.sql_client import SqlClient
from ehat_semantic_interfaces.references import SemanticModelReference
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture, SemanticManifestSetup
from tests_ehat.sql.compare_sql_plan import assert_rendered_sql_equal

logger = logging.getLogger(__name__)


@pytest.mark.duckdb_only
@pytest.mark.sql_engine_snapshot
def test_convert_table_semantic_model_without_simple_metrics(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    sql_client: SqlClient,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """Simple test for converting a table semantic model. Since there are no simple-metric inputs, primary time is not checked."""
    users_data_set = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST].data_set_mapping[
        "users_latest"
    ]

    assert_spec_set_snapshot_equal(
        request=request,
        snapshot_configuration=ehat_test_configuration,
        set_id="result0",
        spec_set=users_data_set.instance_set.spec_set,
    )
    assert users_data_set.semantic_model_reference == SemanticModelReference(semantic_model_name="users_latest")
    assert_rendered_sql_equal(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        plan_id="plan0",
        sql_plan_node=users_data_set.checked_sql_select_node,
        sql_client=sql_client,
    )


@pytest.mark.duckdb_only
@pytest.mark.sql_engine_snapshot
def test_convert_table_semantic_model_with_simple_metrics(
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    sql_client: SqlClient,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    """Complete test of table semantic model conversion. This includes the full set of simple-metric inputs/entities/dimensions.

    Measures trigger a primary time dimension validation. Additionally, this includes both categorical and time
    dimension types, which should cover most, if not all, of the table source branches in the target class.
    """
    id_verifications_data_set = ehat_engine_test_fixture_mapping[
        SemanticManifestSetup.SIMPLE_MANIFEST
    ].data_set_mapping["id_verifications"]

    assert_spec_set_snapshot_equal(
        request=request,
        snapshot_configuration=ehat_test_configuration,
        set_id="result0",
        spec_set=id_verifications_data_set.instance_set.spec_set,
    )

    assert id_verifications_data_set.semantic_model_reference == SemanticModelReference(
        semantic_model_name="id_verifications"
    )
    assert_rendered_sql_equal(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        plan_id="plan0",
        sql_plan_node=id_verifications_data_set.checked_sql_select_node,
        sql_client=sql_client,
    )


@pytest.mark.duckdb_only
@pytest.mark.sql_engine_snapshot
def test_convert_query_semantic_model(  # noqa: D103
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    sql_client: SqlClient,
    ehat_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, EhatEngineTestFixture],
) -> None:
    bookings_data_set = ehat_engine_test_fixture_mapping[SemanticManifestSetup.SIMPLE_MANIFEST].data_set_mapping[
        "revenue"
    ]

    assert_rendered_sql_equal(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        plan_id="plan0",
        sql_plan_node=bookings_data_set.checked_sql_select_node,
        sql_client=sql_client,
    )
