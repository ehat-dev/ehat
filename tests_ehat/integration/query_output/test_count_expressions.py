from __future__ import annotations

import logging

import pytest

from ehat.engine.ehat_engine import EhatQueryRequest
from ehat_semantic_interfaces.implementations.metric import PydanticMetric
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from ehat_semantic_interfaces.transformations.convert_count import ConvertCountMetricToSumRule
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture
from tests_ehat.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)


@pytest.mark.parametrize(
    "expr",
    (
        "referrer_id = 'u0003141' OR is_instant",
        "referrer_id = 'u0003141' AND is_instant",
        "NOT referrer_id = 'u0003141'",
        "referrer_id",
    ),
)
def test_count_expression(
    simple_semantic_manifest: PydanticSemanticManifest, it_helpers: IntegrationTestHelpers, expr: str
) -> None:
    """A `count` metric gives the same number as `COUNT(expr)`. Some bookings have no referrer."""
    manifest = simple_semantic_manifest.copy(deep=True)
    manifest.metrics.append(
        PydanticMetric.parse_obj(
            {
                "name": "counted_bookings",
                "type": "simple",
                "type_params": {
                    "expr": expr,
                    "metric_aggregation_params": {
                        "semantic_model": "bookings_source",
                        "agg": "count",
                        "agg_time_dimension": "ds",
                    },
                },
            }
        )
    )
    ConvertCountMetricToSumRule.transform_model(manifest)
    engine = EhatEngineTestFixture.from_parameters(it_helpers.sql_client, manifest).ehat_engine

    result = engine.query(EhatQueryRequest.create(metric_names=("counted_bookings",))).result_df
    expected = it_helpers.sql_client.query(f"SELECT COUNT({expr}) FROM {it_helpers.source_schema}.fct_bookings")
    if result is None or result.rows != expected.rows:
        pytest.fail(f"Expected {expected}, got {result}")
