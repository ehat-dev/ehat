from __future__ import annotations

import datetime as dt
import logging
from typing import Mapping

import pytest

from metricflow.engine.metricflow_engine import MetricFlowQueryRequest
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow_semantic_interfaces.implementations.elements.dimension import (
    PydanticDimension,
    PydanticDimensionTypeParams,
)
from metricflow_semantic_interfaces.type_enums import DimensionType, TimeGranularity
from tests_metricflow.fixtures.manifest_fixtures import MetricFlowEngineTestFixture, SemanticManifestSetup
from tests_metricflow.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)


@pytest.mark.duckdb_only
@pytest.mark.parametrize("level", (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5))
def test_partition_of_first_table_with_scd_table_behind_it(
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
    it_helpers: IntegrationTestHelpers,
    level: SqlOptimizationLevel,
) -> None:
    """Keep the partition of the first table for bookings without a valid row in the SCD table.

    The first table is joined on its own, and once more to reach the SCD table. Both joins have the partition column.
    """
    manifest = mf_engine_test_fixture_mapping[SemanticManifestSetup.SCD_MANIFEST].semantic_manifest.copy(deep=True)
    lux_listing_mapping = next(model for model in manifest.semantic_models if model.name == "lux_listing_mapping")
    lux_listing_mapping.dimensions.append(
        PydanticDimension(
            name="ds_partitioned",
            type=DimensionType.TIME,
            is_partition=True,
            type_params=PydanticDimensionTypeParams(time_granularity=TimeGranularity.DAY),
            # There is no valid row in the SCD table for the first partition.
            expr="CASE WHEN listing_id = 'l2718281' THEN DATE '2019-12-19' ELSE DATE '2020-01-01' END",
        )
    )
    engine = MetricFlowEngineTestFixture.from_parameters(it_helpers.sql_client, manifest).metricflow_engine

    result = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("bookings",),
            group_by_names=("listing__ds_partitioned__day", "listing__lux_listing__is_confirmed_lux"),
            sql_optimization_level=level,
        )
    ).result_df
    # The last row has the bookings that don't match a partition.
    expected_rows = ((dt.datetime(2019, 12, 19), None, 6), (dt.datetime(2020, 1, 1), True, 3), (None, None, 278))
    if result is None or sorted(result.rows, key=str) != sorted(expected_rows, key=str):
        pytest.fail(f"Expected {expected_rows}, got {result and result.rows}")
