from __future__ import annotations

import datetime
import logging
from copy import deepcopy
from typing import Optional

import pytest
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from metricflow_semantics.specs.query_param_implementations import TimeDimensionParameter

from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
from metricflow_semantic_interfaces.implementations.filters.where_filter import (
    PydanticWhereFilter,
    PydanticWhereFilterIntersection,
)
from metricflow_semantic_interfaces.implementations.metric import PydanticMetricInputMeasure
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from metricflow_semantic_interfaces.transformations.replace_input_measures_with_simple_metrics_transformation import (
    ReplaceInputMeasuresWithSimpleMetricsTransformationRule,
)
from tests_metricflow.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)


@pytest.mark.duckdb_only
@pytest.mark.parametrize("impossible", [False, True])
@pytest.mark.parametrize("legacy_measure", [True, False])
def test_conversion_event_filters(
    simple_semantic_manifest: PydanticSemanticManifest,
    it_helpers: IntegrationTestHelpers,
    impossible: bool,
    legacy_measure: bool,
) -> None:
    """Filter purchases on their own date and session before matching visits."""
    manifest = deepcopy(simple_semantic_manifest)
    metrics = {metric.name: metric for metric in manifest.metrics}
    rate = metrics["visit_buy_conversion_rate_7days"]
    params = rate.type_params.conversion_type_params
    assert params and params.conversion_metric
    sessions = "('missing')" if impossible else "('s1', 's14')"
    predicate = PydanticWhereFilterIntersection(
        where_filters=[PydanticWhereFilter(where_sql_template="{{ Entity('session_id') }} IN " + sessions)]
    )
    if legacy_measure:
        params.conversion_metric = None
        params.conversion_measure = PydanticMetricInputMeasure(name="buys", filter=predicate)
        ReplaceInputMeasuresWithSimpleMetricsTransformationRule.transform_model(manifest)
    else:
        params.conversion_metric.filter = predicate
    assert params.conversion_metric
    metrics[params.conversion_metric.name].filter = PydanticWhereFilterIntersection(
        where_filters=[PydanticWhereFilter(where_sql_template="{{ TimeDimension('buy__ds', 'day') }} < '2020-01-07'")]
    )
    engine = MetricFlowEngine(SemanticManifestLookup(manifest), it_helpers.sql_client)
    result = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=(rate.name,),
            where_constraints=("{{ Dimension('visit__referrer_id') }} IS NOT NULL",),
            group_by_names=("metric_time__day",),
            order_by_names=("metric_time__day",),
        )
    ).result_df
    assert result is not None
    # The Jan 2 purchase belongs to a Jan 1 visit. The same user bought again on Jan 7.
    assert result.rows == tuple(
        (datetime.datetime(2020, 1, day), 0.25 if day == 1 and not impossible else None)
        for day in (1, 2, 3, 4, 6, 7, 10, 12)
    )


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    "conditions, expected_rate",
    [
        ((), 8 / 16),
        (("1 = 0",), None),
        (("{{ Dimension('user__home_state_latest') }} = 'CA'",), 2 / 16),
    ],
)
def test_conversion_reference_filter(
    simple_semantic_manifest: PydanticSemanticManifest,
    it_helpers: IntegrationTestHelpers,
    conditions: tuple[str, ...],
    expected_rate: Optional[float],
) -> None:
    """Only purchases are filtered, even when the predicate requires joining the user table."""
    manifest = deepcopy(simple_semantic_manifest)
    rate = next(metric for metric in manifest.metrics if metric.name == "visit_buy_conversion_rate_7days")
    params = rate.type_params.conversion_type_params
    assert params and params.conversion_metric
    params.conversion_metric.filter = PydanticWhereFilterIntersection(
        where_filters=[PydanticWhereFilter(where_sql_template=condition) for condition in conditions]
    )
    engine = MetricFlowEngine(SemanticManifestLookup(manifest), it_helpers.sql_client)
    result = engine.query(MetricFlowQueryRequest.create(metric_names=(rate.name,))).result_df
    assert result is not None
    assert result.rows == ((expected_rate,),)


@pytest.mark.duckdb_only
def test_conversion_filter_scopes_with_session_matching(
    simple_semantic_manifest: PydanticSemanticManifest, it_helpers: IntegrationTestHelpers
) -> None:
    """The visit date and purchase date can differ, even when matching by session."""
    manifest = deepcopy(simple_semantic_manifest)
    metrics = {metric.name: metric for metric in manifest.metrics}
    rate = metrics["visit_buy_conversion_rate_by_session"]
    params = rate.type_params.conversion_type_params
    assert params and params.base_metric and params.conversion_metric
    metrics[params.base_metric.name].filter = PydanticWhereFilterIntersection(
        where_filters=[PydanticWhereFilter(where_sql_template="{{ Dimension('visit__referrer_id') }} != 'user_2'")]
    )
    params.base_metric.filter = PydanticWhereFilterIntersection(
        where_filters=[
            PydanticWhereFilter(where_sql_template="{{ TimeDimension('metric_time', 'day') }} = '2020-01-02'")
        ]
    )
    params.conversion_metric.filter = PydanticWhereFilterIntersection(
        where_filters=[
            PydanticWhereFilter(where_sql_template="{{ TimeDimension('metric_time', 'day') }} = '2020-01-04'"),
            PydanticWhereFilter(where_sql_template="{{ Entity('session_id') }} = 's6'"),
        ]
    )
    engine = MetricFlowEngine(SemanticManifestLookup(manifest), it_helpers.sql_client)
    result = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=(rate.name,), group_by=(TimeDimensionParameter("visit__ds", grain="day", alias="visit_day"),)
        )
    ).result_df
    assert result is not None
    assert result.column_names[0] == "visit_day"
    assert result.rows == ((datetime.datetime(2020, 1, 2), 1 / 3),)
