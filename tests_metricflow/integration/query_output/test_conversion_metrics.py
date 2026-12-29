from __future__ import annotations

import copy
import datetime
import logging

import pytest
from _pytest.fixtures import FixtureRequest
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from metricflow_semantics.test_helpers.config_helpers import MetricFlowTestConfiguration

import metricflow
from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
from metricflow.protocols.sql_client import SqlClient
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow_semantic_interfaces.implementations.metric import (
    PydanticConversionTypeParams,
    PydanticMetric,
    PydanticMetricInput,
    PydanticMetricTypeParams,
)
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from metricflow_semantic_interfaces.type_enums import ConversionCalculationType, MetricType
from tests_metricflow.integration.conftest import IntegrationTestHelpers
from tests_metricflow.snapshot_utils import assert_str_snapshot_equal

logger = logging.getLogger(__name__)


@pytest.mark.sql_engine_snapshot
def test_conversion_metric(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Test query against a conversion metric."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversion_rate",),
            group_by_names=("metric_time",),
            order_by_names=("metric_time",),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_metric_with_window(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Test query against a conversion metric with a window."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversion_rate_7days",),
            group_by_names=("metric_time",),
            order_by_names=("metric_time",),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_metric_with_categorical_filter(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Test query against a conversion metric with a categorical filter."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversion_rate",),
            group_by_names=("metric_time", "visit__referrer_id"),
            order_by_names=("metric_time", "visit__referrer_id"),
            where_constraints=("{{ Dimension('visit__referrer_id') }} = 'fb_ad_1'",),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_metric_with_time_constraint(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Test query against a conversion metric with a time constraint and categorical filter."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversion_rate",),
            group_by_names=("visit__referrer_id",),
            order_by_names=("visit__referrer_id",),
            where_constraints=("{{ Dimension('visit__referrer_id') }} = 'fb_ad_1'",),
            time_constraint_start=datetime.datetime(2020, 1, 1),
            time_constraint_end=datetime.datetime(2020, 1, 2),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_metric_with_window_and_time_constraint(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Test query against a conversion metric with a window, time constraint, and categorical filter."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversion_rate_7days",),
            group_by_names=(
                "metric_time",
                "visit__referrer_id",
            ),
            order_by_names=("metric_time", "visit__referrer_id"),
            where_constraints=("{{ Dimension('visit__referrer_id') }} = 'fb_ad_1'",),
            time_constraint_start=datetime.datetime(2020, 1, 1),
            time_constraint_end=datetime.datetime(2020, 1, 2),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_metric_with_filter_not_in_group_by(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Test query against a conversion metric with a filter that doesn't exist in group by."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversions",),
            time_constraint_start=datetime.datetime(2020, 1, 1),
            time_constraint_end=datetime.datetime(2020, 1, 1),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_metric_with_different_time_dimension_grains(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Test query against a conversion metric with a filter that doesn't exist in group by."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversion_rate_with_monthly_conversion",),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.duckdb_only
@pytest.mark.sql_engine_snapshot
def test_conversion_metric_with_metric_definition_filter(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Test query against a conversion metric that has a filter defined in the YAML metric definition."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversion_rate_with_filter",),
            group_by_names=("metric_time",),
            order_by_names=("metric_time",),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_metric_queried_with_its_conversion_input_metric(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """The conversion rate must not change when the conversion-side input metric is added.

    Regression test for a conversion overcount: the combined plan wrapped the
    conversion de-duplication sub-query in a shape the sub-query reducer collapsed,
    which inlined the generated-UUID de-duplication key into the window PARTITION BY
    and made every row its own partition. The window then kept fan-out duplicates and
    the conversion rate read high (0.75 where the standalone query reads 0.5).
    """
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversion_rate_7days", "buys_null_filled"),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.usefixtures("create_source_tables")
def test_conversion_count_without_fill_nulls_o5_matches_o1(
    caplog: pytest.LogCaptureFixture,
    simple_semantic_manifest: PydanticSemanticManifest,
    sql_client: SqlClient,
) -> None:
    """Tests that an ungrouped CONVERSIONS metric without fill_nulls_with runs at O5 without fallback and matches O1."""
    manifest_copy = copy.deepcopy(simple_semantic_manifest)
    manifest_copy.metrics.append(
        PydanticMetric(
            name="visit_buy_conversions_no_fill",
            description="Conversion count without fill_nulls_with",
            type=MetricType.CONVERSION,
            type_params=PydanticMetricTypeParams(
                conversion_type_params=PydanticConversionTypeParams(
                    base_metric=PydanticMetricInput(name="visits"),
                    conversion_metric=PydanticMetricInput(name="buys"),
                    entity="user",
                    calculation=ConversionCalculationType.CONVERSIONS,
                )
            ),
        )
    )
    engine = MetricFlowEngine(
        semantic_manifest_lookup=SemanticManifestLookup(manifest_copy),
        sql_client=sql_client,
    )

    o5_request = MetricFlowQueryRequest.create(
        metric_names=("visit_buy_conversions_no_fill",),
        group_by_names=(),
        sql_optimization_level=SqlOptimizationLevel.O5,
    )
    o1_request = MetricFlowQueryRequest.create(
        metric_names=("visit_buy_conversions_no_fill",),
        group_by_names=(),
        sql_optimization_level=SqlOptimizationLevel.O1,
    )

    with caplog.at_level(logging.ERROR, logger=metricflow.__name__):
        o5_explain = engine.explain(o5_request)
        o5_result = engine.query(o5_request)
    assert len(caplog.records) == 0, f"Unexpected O5 fallback errors: {[r.getMessage() for r in caplog.records]}"
    assert "WITH " in o5_explain.sql_statement.sql

    o1_explain = engine.explain(o1_request)
    assert o5_explain.sql_statement.sql != o1_explain.sql_statement.sql

    o1_result = engine.query(o1_request)
    assert o5_result.result_df is not None
    assert o1_result.result_df is not None
    assert o5_result.result_df.rows == o1_result.result_df.rows
    assert len(o5_result.result_df.rows) == 1
