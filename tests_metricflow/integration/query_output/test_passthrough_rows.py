"""Result checks for metrics that share a query with other metrics."""

from __future__ import annotations

import datetime
import logging
from collections.abc import Mapping, Sequence

import pytest
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup

from metricflow.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
from metricflow_semantic_interfaces.implementations.metric import PydanticMetric
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from tests_metricflow.integration.conftest import IntegrationTestHelpers
from tests_metricflow.sql.compare_data_table import assert_data_tables_equal

logger = logging.getLogger(__name__)

# The expression and the input metrics of each derived metric. COALESCE returns 0, not NULL, when no input has a value.
_DERIVED_METRICS: Mapping[str, tuple[str, Sequence[Mapping[str, str]]]] = {
    "bookings_or_zero": ("COALESCE(bookings, 0)", [{"name": "bookings"}]),
    "bookings_minus_views": (
        "COALESCE(bookings, 0) - COALESCE(views, 0)",
        [{"name": "bookings"}, {"name": "views"}],
    ),
    "views_minus_bookings": ("views - bookings", [{"name": "bookings"}, {"name": "views"}]),
    "listings_or_zero": ("COALESCE(listings, 0)", [{"name": "listings"}]),
    "bookings_plus_listings": (
        "COALESCE(bookings, 0) + COALESCE(listings_or_zero, 0)",
        [{"name": "bookings"}, {"name": "listings_or_zero"}],
    ),
    "bookings_minus_views_1_day_ago": (
        "bookings_minus_views",
        [{"name": "bookings_minus_views", "offset_window": "1 day"}],
    ),
    "views_minus_bookings_7_days_ago": (
        "views_minus_bookings",
        [{"name": "views_minus_bookings", "offset_window": "7 day"}],
    ),
    "first_day_balance_or_zero": (
        "COALESCE(total_account_balance_first_day, 0)",
        [{"name": "total_account_balance_first_day"}],
    ),
    "twice_filled_bookings": (
        "2 * bookings_fill_nulls_with_0_without_time_spine",
        [{"name": "bookings_fill_nulls_with_0_without_time_spine"}],
    ),
    "renamed_twice_filled_bookings": (
        "COALESCE(renamed, 0)",
        [{"name": "twice_filled_bookings", "alias": "renamed"}],
    ),
}


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    ("metric_names", "group_by_name"),
    [
        # Both read bookings, but `booking_payments` uses the payment date.
        (("booking_payments", "bookings_or_zero"), "metric_time__day"),
        # `bookings` is also available from the query for `bookings_minus_views`, along with dates that only have views.
        (("bookings_minus_views", "bookings_plus_listings"), "metric_time__day"),
        # Both use the same inputs, but have values on different dates.
        (("bookings_minus_views_1_day_ago", "views_minus_bookings_7_days_ago"), "metric_time__day"),
        # Only the first metric has a row for every date.
        (("bookings_join_to_time_spine", "bookings_or_zero"), "metric_time__day"),
        # The second metric only has users with an account on the first date.
        (("account_balance", "first_day_balance_or_zero"), "user"),
        # The query for `bookings` also has an input of the other metric. That input should not be in the result.
        (("renamed_twice_filled_bookings", "bookings", "booking_payments"), "metric_time__day"),
    ],
    ids=["same_model", "derived_input", "different_offsets", "every_date", "first_date", "requested_columns"],
)
def test_shared_query_keeps_missing_values(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    metric_names: tuple[str, ...],
    group_by_name: str,
) -> None:
    """Sharing queries must not change the result, e.g. a date that only one metric has must not turn NULL into 0."""
    manifest = simple_semantic_manifest.copy(deep=True)
    for name, (expr, input_metrics) in _DERIVED_METRICS.items():
        manifest.metrics.append(
            PydanticMetric.parse_obj(
                {"name": name, "type": "derived", "type_params": {"expr": expr, "metrics": list(input_metrics)}}
            )
        )
    engine = MetricFlowEngine(
        semantic_manifest_lookup=SemanticManifestLookup(manifest), sql_client=it_helpers.sql_client
    )
    separate, shared = (
        engine.query(
            MetricFlowQueryRequest.create(
                metric_names=metric_names,
                group_by_names=(group_by_name,),
                order_by_names=(group_by_name,),
                time_constraint_start=datetime.datetime(2019, 12, 1),
                time_constraint_end=datetime.datetime(2020, 1, 31),
                dataflow_plan_optimizations=optimizations,
            )
        ).result_df
        for optimizations in (frozenset(), frozenset((DataflowPlanOptimization.PASSTHROUGH_METRIC_EVALUATION,)))
    )
    if separate is None or shared is None:
        pytest.fail("Expected results from both queries")
    if not any(None in row for row in separate.rows):
        pytest.fail("The test data needs a row where a metric has no value")
    assert_data_tables_equal(actual=shared, expected=separate)
