from __future__ import annotations

import datetime as dt
import logging

import pytest

from metricflow.engine.metricflow_engine import MetricFlowQueryRequest
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from metricflow_semantic_interfaces.type_enums import TimeGranularity
from tests_metricflow.fixtures.manifest_fixtures import MetricFlowEngineTestFixture
from tests_metricflow.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)


@pytest.mark.duckdb_only
@pytest.mark.parametrize("level", (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5))
def test_join_daily_partition_to_monthly_partition(
    simple_semantic_manifest: PydanticSemanticManifest, it_helpers: IntegrationTestHelpers, level: SqlOptimizationLevel
) -> None:
    """Match each daily verification to the user's snapshot for that month, not only those on the first of the month."""
    manifest = simple_semantic_manifest.copy(deep=True)
    users = next(model for model in manifest.semantic_models if model.name == "users_ds_source")
    partition = next(dimension for dimension in users.dimensions if dimension.name == "ds_partitioned")
    if partition.type_params is None:
        pytest.fail("Expected a time dimension")
    partition.type_params.time_granularity = TimeGranularity.MONTH
    # The table has a snapshot for January 1 and 2. Keep the first one as the monthly snapshot.
    partition.expr = "CASE WHEN ds_partitioned = '2020-01-01' THEN ds_partitioned END"
    engine = MetricFlowEngineTestFixture.from_parameters(it_helpers.sql_client, manifest).metricflow_engine

    result = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("identity_verifications",),
            group_by_names=("verification__ds_partitioned__day", "user__home_state"),
            order_by_names=("verification__ds_partitioned__day", "user__home_state"),
            sql_optimization_level=level,
        )
    ).result_df
    expected = ((dt.datetime(2020, 1, 1), "CA", 2), (dt.datetime(2020, 1, 2), "CA", 2))
    if result is None or result.rows != expected:
        pytest.fail(f"Expected {expected}, got {result}")
