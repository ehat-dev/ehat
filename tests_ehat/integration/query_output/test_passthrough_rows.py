"""Result checks for metrics that share a query with other metrics."""

from __future__ import annotations

import datetime
import logging
from collections.abc import Mapping, Sequence

import pytest
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from typing_extensions import override

from ehat.dataflow.dataflow_plan import DataflowPlanNode
from ehat.dataflow.dataflow_plan_visitor import DataflowPlanNodeVisitorWithDefaultHandler
from ehat.dataflow.nodes.compute_metrics import ComputeMetricsNode
from ehat.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from ehat_semantic_interfaces.implementations.metric import PydanticMetric
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from tests_ehat.integration.conftest import IntegrationTestHelpers
from tests_ehat.sql.compare_data_table import assert_data_tables_equal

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
    "bookings_change": (
        "COALESCE(bookings, 0) - COALESCE(last_week, 0)",
        [{"name": "bookings"}, {"name": "bookings", "offset_window": "7 day", "alias": "last_week"}],
    ),
    "bookings_growth": (
        "change / NULLIF(last_week, 0)",
        [
            {"name": "bookings_change", "alias": "change"},
            {"name": "bookings", "offset_window": "7 day", "alias": "last_week"},
        ],
    ),
    "bookings_change_per_view": (
        "change / NULLIF(last_week, 0)",
        [
            {"name": "bookings_change", "alias": "change"},
            {"name": "views", "offset_window": "7 day", "alias": "last_week"},
        ],
    ),
    "fee": ("2 * bookings", [{"name": "bookings"}]),
    "cost": ("fee + bookings", [{"name": "fee"}, {"name": "bookings"}]),
    "instant_fee": ("2 * bookings", [{"name": "instant_bookings", "alias": "bookings"}]),
    "instant_cost": (
        "instant_fee + bookings",
        [{"name": "instant_fee"}, {"name": "instant_bookings", "alias": "bookings"}],
    ),
    "instant_share": ("instant_bookings / bookings", [{"name": "instant_bookings"}, {"name": "bookings"}]),
    "referred_share": ("referred_bookings / bookings", [{"name": "referred_bookings"}, {"name": "bookings"}]),
    "sum_of_shares": (
        "instant + referred",
        [{"name": "instant_share", "alias": "instant"}, {"name": "referred_share", "alias": "referred"}],
    ),
}


def _add_derived_metrics(manifest: PydanticSemanticManifest) -> PydanticSemanticManifest:
    """Return a copy of the manifest that also has `_DERIVED_METRICS`."""
    new_manifest = manifest.copy(deep=True)
    for name, (expr, input_metrics) in _DERIVED_METRICS.items():
        new_manifest.metrics.append(
            PydanticMetric.parse_obj(
                {"name": name, "type": "derived", "type_params": {"expr": expr, "metrics": list(input_metrics)}}
            )
        )
    return new_manifest


class _PassthroughMetricVisitor(DataflowPlanNodeVisitorWithDefaultHandler[Sequence[str]]):
    """Returns the column names of the metrics that a node passes through."""

    @override
    def _default_handler(self, node: DataflowPlanNode) -> Sequence[str]:
        return ()

    @override
    def visit_compute_metrics_node(self, node: ComputeMetricsNode) -> Sequence[str]:
        return tuple(metric_spec.alias or metric_spec.element_name for metric_spec in node.passthrough_metric_specs)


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
    manifest = _add_derived_metrics(simple_semantic_manifest)
    engine = EhatEngine(semantic_manifest_lookup=SemanticManifestLookup(manifest), sql_client=it_helpers.sql_client)
    separate, shared = (
        engine.query(
            EhatQueryRequest.create(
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


@pytest.mark.parametrize(
    "metric_names",
    [
        # One input is `bookings` with a filter for luxury listings.
        ("bookings", "lux_booking_value_rate_expr"),
        # The filtered input is a derived metric.
        ("average_booking_value", "instant_booking_fraction_of_max_value"),
        # One input is `booking_value` with a time offset.
        ("booking_value", "booking_fees_last_week_per_booker_this_week"),
        # The filtered input has the alias `AVERAGE_BOOKING_VALUE`.
        ("average_booking_value", "upper_case_alias_ratio"),
        # Both have the input `last_week`. It is from bookings for one, and from views for the other.
        ("bookings_growth", "bookings_change_per_view"),
        # Both have the input `bookings`. It is an alias of `instant_bookings` for one of them.
        ("instant_cost", "cost"),
    ],
    ids=["filter", "filter_on_derived", "offset", "upper_case_alias", "same_alias", "alias_of_another_metric"],
)
def test_shared_query_keeps_metric_variants_apart(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    metric_names: tuple[str, ...],
) -> None:
    """A metric must not take the values of the same metric with a filter or a time offset."""
    manifest = _add_derived_metrics(simple_semantic_manifest)
    manifest.metrics.append(
        PydanticMetric.parse_obj(
            {
                "name": "upper_case_alias_ratio",
                "type": "ratio",
                "type_params": {
                    "numerator": {
                        "name": "average_booking_value",
                        "alias": "AVERAGE_BOOKING_VALUE",
                        "filter": "{{ Dimension('booking__is_instant') }}",
                    },
                    "denominator": {"name": "max_booking_value"},
                },
            }
        )
    )
    engine = EhatEngine(semantic_manifest_lookup=SemanticManifestLookup(manifest), sql_client=it_helpers.sql_client)
    separate, shared = (
        engine.query(
            EhatQueryRequest.create(
                metric_names=metric_names,
                group_by_names=("metric_time__month",),
                order_by_names=("metric_time__month",),
                dataflow_plan_optimizations=optimizations,
            )
        ).result_df
        for optimizations in (frozenset(), DataflowPlanOptimization.all_optimizations())
    )
    if separate is None or shared is None:
        pytest.fail("Expected results from both queries")
    assert_data_tables_equal(actual=shared, expected=separate)


@pytest.mark.parametrize(
    "metric_names, expected_passthrough_columns",
    [
        (("bookings_minus_views", "views_minus_bookings", "bookings", "listings"), ["bookings"]),
        # The bookings of last week are an input of `bookings_change` and of `bookings_growth`.
        (("bookings_growth",), ["last_week"]),
        # Both shares could return the bookings. One of them does, and then the step for their sum.
        (("sum_of_shares", "bookings"), ["bookings", "bookings"]),
    ],
    ids=["same_inputs", "shifted_input", "shared_denominator"],
)
def test_shared_metric_is_passed_through_once(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    metric_names: Sequence[str],
    expected_passthrough_columns: Sequence[str],
) -> None:
    """Two metrics computed from the same inputs must not both return a shared input, e.g. `bookings`.

    Some engines, e.g. PostgreSQL, reject a reference to a column name that a subquery returns twice. DuckDB doesn't, so
    this checks the plan as well.
    """
    manifest = _add_derived_metrics(simple_semantic_manifest)
    engine = EhatEngine(semantic_manifest_lookup=SemanticManifestLookup(manifest), sql_client=it_helpers.sql_client)
    result = engine.query(EhatQueryRequest.create(metric_names=metric_names, group_by_names=("metric_time__day",)))

    passthrough_visitor = _PassthroughMetricVisitor()
    passthrough_columns: list[str] = []
    nodes_to_check: list[DataflowPlanNode] = [result.dataflow_plan.sink_node]
    while nodes_to_check:
        node = nodes_to_check.pop()
        passthrough_columns.extend(node.accept(passthrough_visitor))
        nodes_to_check.extend(node.parent_nodes)
    if passthrough_columns != expected_passthrough_columns:
        pytest.fail(f"Expected {expected_passthrough_columns}, got {passthrough_columns}")
