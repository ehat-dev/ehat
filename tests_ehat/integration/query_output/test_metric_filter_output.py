from __future__ import annotations

import pytest
from _pytest.fixtures import FixtureRequest
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration

from ehat.engine.ehat_engine import EhatQueryRequest
from ehat.protocols.sql_client import SqlClient
from tests_ehat.integration.conftest import IntegrationTestHelpers
from tests_ehat.snapshot_utils import assert_str_snapshot_equal


@pytest.mark.sql_engine_snapshot
def test_query_with_simple_metric_in_where_filter(  # noqa: D103
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    query_result = it_helpers.ehat_engine.query(
        EhatQueryRequest.create(
            metric_names=["listings", "bookings"],
            group_by_names=["listing"],
            order_by_names=["listing"],
            where_constraints=["{{ Metric('bookings', ['listing']) }} > 3"],
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_metric_with_metric_in_where_filter(  # noqa: D103
    request: FixtureRequest,
    ehat_test_configuration: EhatTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    query_result = it_helpers.ehat_engine.query(
        EhatQueryRequest.create(
            metric_names=["active_listings", "bookings"],
            group_by_names=["listing"],
            order_by_names=["listing"],
            where_constraints=["{{ Metric('bookings', ['listing']) }} > 1"],
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        ehat_test_configuration=ehat_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )
