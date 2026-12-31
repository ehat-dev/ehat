from __future__ import annotations

import logging

import pytest
from ehat_semantics.test_helpers.config_helpers import EhatTestConfiguration
from ehat_semantics.toolkit.ehat_type_aliases import AnyLengthTuple

from ehat.engine.ehat_engine import EhatQueryRequest, EhatQueryResult, OutputColumnOrderMode
from ehat.protocols.sql_client import SqlClient
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from tests_ehat.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)


@pytest.mark.duckdb_only
def test_output_column_order(
    ehat_test_configuration: EhatTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Test output columns when `OutputColumnOrderMode.INPUT_ORDER` is used."""
    metric_names: AnyLengthTuple[str] = ("bookings", "listings")
    group_by_names: AnyLengthTuple[str] = ("metric_time__day", "listing", "listing__country_latest")
    query_result: EhatQueryResult = it_helpers.ehat_engine.query(
        EhatQueryRequest.create(
            metric_names=metric_names,
            group_by_names=group_by_names,
            output_column_order_mode=OutputColumnOrderMode.INPUT_ORDER,
        )
    )
    assert query_result.result_df is not None
    output_column_names = query_result.result_df.column_names
    assert tuple(output_column_names) == (
        "metric_time__day",
        "listing",
        "listing__country_latest",
        "bookings",
        "listings",
    )

    # Try out the reversed version at different optimization levels to check CTEs.
    reversed_metric_names = tuple(reversed(metric_names))
    reversed_group_by_names = tuple(reversed(group_by_names))
    reversed_expected_output_column_names = (
        "listing__country_latest",
        "listing",
        "metric_time__day",
        "listings",
        "bookings",
    )

    for optimization_level in SqlOptimizationLevel:
        query_result = it_helpers.ehat_engine.query(
            EhatQueryRequest.create(
                metric_names=reversed_metric_names,
                group_by_names=reversed_group_by_names,
                output_column_order_mode=OutputColumnOrderMode.INPUT_ORDER,
                sql_optimization_level=optimization_level,
            )
        )
        assert query_result.result_df is not None
        output_column_names = query_result.result_df.column_names
        assert tuple(output_column_names) == reversed_expected_output_column_names
