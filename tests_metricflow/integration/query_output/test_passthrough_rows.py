"""Result checks for metrics that share a query with other metrics."""

from __future__ import annotations

import logging

import pytest
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup

from metricflow.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
from metricflow_semantic_interfaces.implementations.metric import PydanticMetric
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from tests_metricflow.integration.conftest import IntegrationTestHelpers
from tests_metricflow.sql.compare_data_table import assert_data_tables_equal

logger = logging.getLogger(__name__)

# Expressions that return 0, not NULL, when no input has a value.
_DERIVED_METRIC_EXPRESSIONS = {
    "bookings_or_zero": ("COALESCE(bookings, 0)", ("bookings",)),
    "bookings_minus_views": ("COALESCE(bookings, 0) - COALESCE(views, 0)", ("bookings", "views")),
    "listings_or_zero": ("COALESCE(listings, 0)", ("listings",)),
    "bookings_plus_listings": (
        "COALESCE(bookings, 0) + COALESCE(listings_or_zero, 0)",
        ("bookings", "listings_or_zero"),
    ),
}


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    "metric_names",
    [
        # Both read bookings, but `booking_payments` uses the payment date.
        ("booking_payments", "bookings_or_zero"),
        # `bookings` is also available from the query for `bookings_minus_views`, along with dates that only have views.
        ("bookings_minus_views", "bookings_plus_listings"),
    ],
    ids=["same_model", "derived_input"],
)
def test_shared_query_keeps_missing_values(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    metric_names: tuple[str, ...],
) -> None:
    """A date that only another metric has must not turn a missing value into 0."""
    manifest = simple_semantic_manifest.copy(deep=True)
    for name, (expr, input_names) in _DERIVED_METRIC_EXPRESSIONS.items():
        manifest.metrics.append(
            PydanticMetric.parse_obj(
                {
                    "name": name,
                    "type": "derived",
                    "type_params": {"expr": expr, "metrics": [{"name": input_name} for input_name in input_names]},
                }
            )
        )
    engine = MetricFlowEngine(
        semantic_manifest_lookup=SemanticManifestLookup(manifest), sql_client=it_helpers.sql_client
    )
    separate, shared = (
        engine.query(
            MetricFlowQueryRequest.create(
                metric_names=metric_names,
                group_by_names=("metric_time__day",),
                order_by_names=("metric_time__day",),
                dataflow_plan_optimizations=optimizations,
            )
        ).result_df
        for optimizations in (frozenset(), frozenset((DataflowPlanOptimization.PASSTHROUGH_METRIC_EVALUATION,)))
    )
    if separate is None or shared is None:
        pytest.fail("Expected results from both queries")
    if not any(None in row for row in separate.rows):
        pytest.fail("The test data needs a date that only one of the metrics has")
    assert_data_tables_equal(actual=shared, expected=separate)
