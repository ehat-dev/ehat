from __future__ import annotations

import datetime
import logging
from copy import deepcopy

import pytest
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup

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
from metricflow_semantic_interfaces.type_enums.aggregation_type import AggregationType
from tests_metricflow.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)


@pytest.mark.usefixtures("create_source_tables")
def test_conversion_count_without_fill_nulls_o5_matches_o1(
    caplog: pytest.LogCaptureFixture,
    simple_semantic_manifest: PydanticSemanticManifest,
    sql_client: SqlClient,
) -> None:
    """Tests that an ungrouped CONVERSIONS metric without fill_nulls_with runs at O5 without fallback and matches O1."""
    manifest_copy = deepcopy(simple_semantic_manifest)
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
    assert "CROSS JOIN" not in o5_explain.sql_statement.sql

    o1_explain = engine.explain(o1_request)
    assert o5_explain.sql_statement.sql != o1_explain.sql_statement.sql

    o1_result = engine.query(o1_request)
    assert o5_result.result_df is not None
    assert o1_result.result_df is not None
    assert o5_result.result_df.rows == o1_result.result_df.rows
    assert o5_result.result_df.rows == ((8,),)


@pytest.mark.duckdb_only
@pytest.mark.parametrize("fill", [None, 0, 7])
def test_conversion_count_preserves_opportunities_and_fill(
    simple_semantic_manifest: PydanticSemanticManifest,
    it_helpers: IntegrationTestHelpers,
    fill: int | None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Only an ungrouped count can omit the separate opportunity aggregate."""
    manifest = deepcopy(simple_semantic_manifest)
    metrics = {metric.name: metric for metric in manifest.metrics}
    count = metrics["visit_buy_conversions"]
    params = count.type_params.conversion_type_params
    assert params and params.conversion_metric
    metrics[params.conversion_metric.name].type_params.fill_nulls_with = fill
    engine = MetricFlowEngine(SemanticManifestLookup(manifest), it_helpers.sql_client)

    # The Jan 4 purchase has two eligible visits. It belongs to Jan 3 only.
    cases: tuple[tuple[str | None, dict[int, int | None], int | None], ...] = (
        (None, {1: 2, 2: 2, 3: 2, 4: fill, 6: fill, 7: 1, 10: 1, 12: fill}, 8),
        ("google_ad_1", {3: 1, 4: fill, 10: 1}, 2),
        ("missing", {}, fill),
    )
    for level in (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5):
        for grouped in (False, True):
            groups = ("metric_time__day",) if grouped else ()
            for referrer, by_day, total in cases:
                query = MetricFlowQueryRequest.create(
                    metric_names=(count.name,),
                    group_by_names=groups,
                    order_by_names=groups,
                    where_constraints=(
                        ("{{ Dimension('visit__referrer_id') }} = '" + referrer + "'",) if referrer else ()
                    ),
                    sql_optimization_level=level,
                )
                result = engine.query(query)
                assert result.result_df is not None
                if grouped:
                    assert result.result_df.rows == tuple(
                        (datetime.datetime(2020, 1, day), value) for day, value in by_day.items()
                    )
                else:
                    assert "CROSS JOIN" not in result.sql
                    assert result.result_df.rows == ((total,),)
    assert not any(record.levelno >= logging.ERROR for record in caplog.records)


@pytest.mark.duckdb_only
def test_conversion_count_distinct_and_rate(
    simple_semantic_manifest: PydanticSemanticManifest,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Eight purchases by seven users convert sixteen visits, including repeated opportunities."""
    manifest = deepcopy(simple_semantic_manifest)
    metrics = {metric.name: metric for metric in manifest.metrics}
    count = metrics["visit_buy_conversions"]
    params = count.type_params.conversion_type_params
    assert params and params.conversion_metric
    purchases = metrics[params.conversion_metric.name].type_params
    assert purchases.metric_aggregation_params
    purchases.metric_aggregation_params.agg = AggregationType.COUNT_DISTINCT
    purchases.expr = "user_id"
    engine = MetricFlowEngine(SemanticManifestLookup(manifest), it_helpers.sql_client)
    for level in (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5):
        distinct = engine.query(MetricFlowQueryRequest.create(metric_names=(count.name,), sql_optimization_level=level))
        assert distinct.result_df is not None
        assert distinct.result_df.rows == ((7,),)
        rate = it_helpers.mf_engine.query(
            MetricFlowQueryRequest.create(
                metric_names=("visit_buy_conversion_rate_7days",), sql_optimization_level=level
            )
        )
        assert rate.result_df is not None
        assert rate.result_df.rows == ((0.5,),)
