from __future__ import annotations

import logging

import pytest
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup

from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
from metricflow.protocols.sql_client import SqlClient
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow_semantic_interfaces.implementations.filters.where_filter import (
    PydanticWhereFilter,
    PydanticWhereFilterIntersection,
)
from metricflow_semantic_interfaces.implementations.metric import PydanticMetric
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from metricflow_semantic_interfaces.test_utils import as_datetime
from metricflow_semantic_interfaces.transformations.replace_input_measures_with_simple_metrics_transformation import (
    ReplaceInputMeasuresWithSimpleMetricsTransformationRule,
)
from tests_metricflow.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)


def _filtered_cumulative_engine(
    simple_semantic_manifest: PydanticSemanticManifest, sql_client: SqlClient, filter_location: str, predicate: str
) -> MetricFlowEngine:
    """Build the same cumulative metric via measure migration or a native input reference."""
    manifest = simple_semantic_manifest.copy(deep=True)
    if filter_location == "simple":
        revenue = next(metric for metric in manifest.metrics if metric.name == "revenue")
        revenue.filter = PydanticWhereFilterIntersection(
            where_filters=[PydanticWhereFilter(where_sql_template=predicate)]
        )
        params: dict[str, object] = {"cumulative_type_params": {"metric": {"name": "revenue"}}}
    elif filter_location == "measure":
        params = {"measure": {"name": "txn_revenue", "filter": predicate}}
    else:
        params = {"cumulative_type_params": {"metric": {"name": "revenue", "filter": predicate}}}
    manifest.metrics.append(
        PydanticMetric.parse_obj({"name": "filtered_revenue", "type": "cumulative", "type_params": params})
    )
    ReplaceInputMeasuresWithSimpleMetricsTransformationRule.transform_model(manifest)
    return MetricFlowEngine(semantic_manifest_lookup=SemanticManifestLookup(manifest), sql_client=sql_client)


@pytest.mark.duckdb_only
@pytest.mark.parametrize("level", SqlOptimizationLevel)
@pytest.mark.parametrize("filter_location", ["measure", "metric", "simple"])
@pytest.mark.parametrize(
    "predicate, expected",
    [
        ("{{ Dimension('user__home_state_latest') }} = 'CA'", 5000),
        ("{{ TimeDimension('revenue_instance__ds', 'day') }} >= '2020-03-01'", 3000),
    ],
)
def test_cumulative_input_filter(
    simple_semantic_manifest: PydanticSemanticManifest,
    it_helpers: IntegrationTestHelpers,
    filter_location: str,
    predicate: str,
    expected: int,
    level: SqlOptimizationLevel,
) -> None:
    """The input predicate selects transactions and the query predicate selects balances."""
    engine = _filtered_cumulative_engine(simple_semantic_manifest, it_helpers.sql_client, filter_location, predicate)
    result = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["filtered_revenue"],
            sql_optimization_level=level,
            group_by_names=["metric_time__day"],
            order_by_names=["metric_time__day"],
            where_constraints=["{{ TimeDimension('metric_time', 'day') }} BETWEEN '2020-03-01' AND '2020-03-02'"],
        )
    ).result_df
    assert result is not None
    assert result.rows == ((as_datetime("2020-03-01"), expected), (as_datetime("2020-03-02"), expected))


@pytest.mark.duckdb_only
@pytest.mark.parametrize("level", SqlOptimizationLevel)
@pytest.mark.parametrize("filter_location", ["measure", "metric", "simple"])
def test_cumulative_mixed_input_filter_with_bounds(
    simple_semantic_manifest: PydanticSemanticManifest,
    it_helpers: IntegrationTestHelpers,
    filter_location: str,
    level: SqlOptimizationLevel,
) -> None:
    """January and the non-CA March transaction both contribute to the April opening balance."""
    predicate = (
        "{{ TimeDimension('metric_time', 'day') }} < '2020-02-01' OR "
        "{{ Dimension('user__home_state_latest') }} != 'CA'"
    )
    engine = _filtered_cumulative_engine(simple_semantic_manifest, it_helpers.sql_client, filter_location, predicate)
    result = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["filtered_revenue"],
            sql_optimization_level=level,
            group_by_names=["revenue_instance__ds__day"],
            order_by_names=["revenue_instance__ds__day"],
            time_constraint_start=as_datetime("2020-04-01"),
            time_constraint_end=as_datetime("2020-04-02"),
        )
    ).result_df
    assert result is not None
    assert result.rows == ((as_datetime("2020-04-01"), 4000), (as_datetime("2020-04-02"), 4000))


@pytest.mark.duckdb_only
@pytest.mark.parametrize("filter_location", ["measure", "metric", "simple"])
def test_cumulative_input_filter_with_ungrouped_bounds(
    simple_semantic_manifest: PydanticSemanticManifest, it_helpers: IntegrationTestHelpers, filter_location: str
) -> None:
    """Count only CA revenue in the requested interval, once per transaction."""
    engine = _filtered_cumulative_engine(
        simple_semantic_manifest,
        it_helpers.sql_client,
        filter_location,
        "{{ Dimension('user__home_state_latest') }} = 'CA'",
    )
    result = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["filtered_revenue"],
            time_constraint_start=as_datetime("2020-02-01"),
            time_constraint_end=as_datetime("2020-03-02"),
        )
    ).result_df
    assert result is not None
    assert result.rows == ((4000,),)
