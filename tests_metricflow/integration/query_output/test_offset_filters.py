"""Result checks for filters and shifted calendar buckets in both evaluation planners."""

from __future__ import annotations

import datetime
import logging
from collections.abc import Mapping

import pytest
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from metricflow_semantics.specs.query_param_implementations import TimeDimensionParameter

from metricflow.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
from metricflow_semantic_interfaces.implementations.metric import PydanticMetric
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from metricflow_semantic_interfaces.type_enums.date_part import DatePart
from tests_metricflow.fixtures.manifest_fixtures import MetricFlowEngineTestFixture, SemanticManifestSetup
from tests_metricflow.integration.conftest import IntegrationTestHelpers
from tests_metricflow.sql.compare_data_table import assert_data_tables_equal

logger = logging.getLogger(__name__)

pytestmark = [
    pytest.mark.duckdb_only,
    pytest.mark.parametrize(
        "optimizations",
        [frozenset(), DataflowPlanOptimization.all_optimizations()],
        ids=["dfs", "passthrough"],
    ),
]


@pytest.mark.parametrize("group_instant", [False, True])
def test_offset_mixed_predicate(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization], group_instant: bool
) -> None:
    """Keep whole input months and evaluate even disjunctions on output time."""
    month = "{{ TimeDimension('metric_time', 'month') }}"
    instant = "{{ Dimension('booking__is_instant') }}"
    groups = ["metric_time__month"]
    if group_instant:
        groups.append("booking__is_instant")
    january = f"{month} = '2020-01-01'"
    days = "{{ TimeDimension('metric_time', 'day') }} BETWEEN '2020-03-01' AND '2020-03-07'"
    for filters, source_filter in (
        ([january, instant], "date_trunc('month', ds) = '2019-12-01' AND is_instant"),
        ([f"{january} AND {instant}"], "date_trunc('month', ds) = '2019-12-01' AND is_instant"),
        ([f"{january} OR {instant}"], "date_trunc('month', ds) = '2019-12-01' OR is_instant"),
        ([days, instant], "ds BETWEEN '2020-02-01' AND '2020-02-07' AND is_instant"),
        ([f"{days} AND {instant}"], "ds BETWEEN '2020-02-01' AND '2020-02-07' AND is_instant"),
    ):
        actual = it_helpers.mf_engine.query(
            MetricFlowQueryRequest.create(
                metric_names=["bookings_1_month_ago"],
                group_by_names=groups,
                where_constraints=filters,
                dataflow_plan_optimizations=optimizations,
            )
        ).result_df
        assert actual is not None
        expected = it_helpers.sql_client.query(
            f"""
            SELECT date_trunc('month', ds) + INTERVAL 1 MONTH AS metric_time__month,
                   {"is_instant AS booking__is_instant," if group_instant else ""}
                   count(*) AS bookings_1_month_ago
            FROM {it_helpers.source_schema}.fct_bookings
            WHERE {source_filter}
            GROUP BY ALL
            """
        )
        assert_data_tables_equal(actual, expected)


@pytest.mark.parametrize("grain", ["year", "week"])
def test_hidden_month_counts_each_booking_once(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization], grain: str
) -> None:
    """A month filter selects output days. Each booking still moves forward to one day."""
    month = "{{ TimeDimension('metric_time', 'month') }}"
    for filters, output_filter in (
        ((), ""),
        ((f"({month} IS NULL OR {month} IS NOT NULL)",), ""),
        ((f"{month} = '2020-03-01'",), "WHERE date_trunc('month', spine.ds) = '2020-03-01'"),
    ):
        actual = it_helpers.mf_engine.query(
            MetricFlowQueryRequest.create(
                metric_names=["bookings_1_month_ago"],
                group_by_names=[f"metric_time__{grain}"],
                where_constraints=filters,
                dataflow_plan_optimizations=optimizations,
            )
        ).result_df
        if actual is None:
            pytest.fail("Expected bookings for the prior-month metric")
        expected = it_helpers.sql_client.query(
            f"""
            SELECT date_trunc('{grain}', spine.ds) AS metric_time__{grain}, count(*) AS bookings_1_month_ago
            FROM {it_helpers.source_schema}.mf_time_spine AS spine
            JOIN {it_helpers.source_schema}.fct_bookings AS b ON spine.ds = b.ds + INTERVAL 1 MONTH
            {output_filter}
            GROUP BY 1
            """
        )
        assert_data_tables_equal(actual, expected)


def test_visible_month_with_date_part_preserves_whole_month(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization]
) -> None:
    """A compatible date part keeps month-end bookings even with a hidden day filter."""
    day = "{{ TimeDimension('metric_time', 'day') }}"
    expected = it_helpers.sql_client.query(
        f"""
        SELECT date_trunc('month', ds) + INTERVAL 1 MONTH AS metric_time__month,
               month(metric_time__month) AS metric_time__extract_month, count(*) AS bookings_1_month_ago
        FROM {it_helpers.source_schema}.fct_bookings
        GROUP BY ALL
        """
    )
    for filters in ((), (f"({day} IS NULL OR {day} IS NOT NULL)",)):
        actual = it_helpers.mf_engine.query(
            MetricFlowQueryRequest.create(
                metric_names=["bookings_1_month_ago"],
                group_by=(
                    TimeDimensionParameter(name="metric_time", grain="month"),
                    TimeDimensionParameter(name="metric_time", date_part=DatePart.MONTH),
                ),
                where_constraints=filters,
                dataflow_plan_optimizations=optimizations,
            )
        ).result_df
        if actual is None:
            pytest.fail("Expected bookings for the prior-month metric")
        assert_data_tables_equal(actual, expected)


def test_hidden_month_with_grouped_dimension(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization]
) -> None:
    """Filter individual output months and booking types before rolling up to a year."""
    month = "{{ TimeDimension('metric_time', 'month') }}"
    instant = "{{ Dimension('booking__is_instant') }}"
    actual = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_1_month_ago"],
            group_by_names=["metric_time__year", "booking__is_instant"],
            where_constraints=[f"({month} = '2020-02-01' AND {instant}) OR {month} = '2020-03-01'"],
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    if actual is None:
        pytest.fail("Expected bookings for the prior-month metric")
    expected = it_helpers.sql_client.query(
        f"""
        SELECT date_trunc('year', spine.ds) AS metric_time__year, b.is_instant AS booking__is_instant,
               count(*) AS bookings_1_month_ago
        FROM {it_helpers.source_schema}.mf_time_spine AS spine
        JOIN {it_helpers.source_schema}.fct_bookings AS b ON spine.ds = b.ds + INTERVAL 1 MONTH
        WHERE (date_trunc('month', spine.ds) = '2020-02-01' AND b.is_instant)
           OR date_trunc('month', spine.ds) = '2020-03-01'
        GROUP BY ALL
        """
    )
    assert_data_tables_equal(actual, expected)


def _lagged_engine(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    metric_name: str,
) -> MetricFlowEngine:
    """Apply one two-day offset to the requested input metric."""
    manifest = simple_semantic_manifest.copy(deep=True)
    manifest.metrics.append(
        PydanticMetric.parse_obj(
            {
                "name": "lagged_metric",
                "type": "derived",
                "type_params": {
                    "expr": metric_name,
                    "metrics": [{"name": metric_name, "offset_window": {"count": 2, "granularity": "day"}}],
                },
            }
        )
    )
    return MetricFlowEngine(semantic_manifest_lookup=SemanticManifestLookup(manifest), sql_client=it_helpers.sql_client)


def test_offset_with_historical_dimension(
    scd_it_helpers: IntegrationTestHelpers,
    mf_engine_test_fixture_mapping: Mapping[SemanticManifestSetup, MetricFlowEngineTestFixture],
    optimizations: frozenset[DataflowPlanOptimization],
) -> None:
    """Resolve capacity on the booking date, even if it changes before the output date."""
    manifest = mf_engine_test_fixture_mapping[SemanticManifestSetup.SCD_MANIFEST].semantic_manifest
    engine = _lagged_engine(scd_it_helpers, manifest, "bookings")
    day = "{{ TimeDimension('metric_time', 'day') }} = '2020-01-03'"
    capacity = "{{ Dimension('listing__capacity') }} > 2"
    expected = scd_it_helpers.sql_client.query(
        f"""
        SELECT TIMESTAMP '2020-01-03' AS metric_time__day, count(*) AS lagged_metric
        FROM {scd_it_helpers.source_schema}.fct_bookings AS b
        JOIN {scd_it_helpers.source_schema}.dim_listings AS d ON b.listing_id = d.listing_id
          AND b.ds >= d.active_from AND (b.ds < d.active_to OR d.active_to IS NULL)
        WHERE b.ds = '2020-01-01' AND d.capacity > 2
        """
    )
    for filters in ([day, capacity], [f"{day} AND {capacity}"]):
        actual = engine.query(
            MetricFlowQueryRequest.create(
                metric_names=["lagged_metric"],
                group_by_names=["metric_time__day"],
                where_constraints=filters,
                dataflow_plan_optimizations=optimizations,
            )
        ).result_df
        assert actual is not None
        assert_data_tables_equal(actual, expected)


@pytest.mark.parametrize("grain", ["week", "month"])
def test_start_of_period_with_midweek_filter(
    it_helpers: IntegrationTestHelpers,
    optimizations: frozenset[DataflowPlanOptimization],
    grain: str,
) -> None:
    """A Tuesday filter selects the period even though its start day is outside the filter."""
    day = "{{ TimeDimension('metric_time', 'day') }} BETWEEN '2019-12-10' AND '2019-12-12'"
    listing = "{{ Entity('listing') }} IS NOT NULL"
    source_filter = "ds = '2019-12-01'" if grain == "week" else "date_trunc('month', ds) = '2019-12-01'"
    expected = it_helpers.sql_client.query(
        f"""
        SELECT date_trunc('{grain}', TIMESTAMP '2019-12-10') AS metric_time__{grain},
               count(*) AS bookings_at_start_of_month
        FROM {it_helpers.source_schema}.fct_bookings WHERE {source_filter} AND listing_id IS NOT NULL
        """
    )
    for filters in ([day, listing], [f"{day} AND {listing}"]):
        actual = it_helpers.mf_engine.query(
            MetricFlowQueryRequest.create(
                metric_names=["bookings_at_start_of_month"],
                group_by_names=[f"metric_time__{grain}"],
                where_constraints=filters,
                dataflow_plan_optimizations=optimizations,
            )
        ).result_df
        assert actual is not None
        assert_data_tables_equal(actual, expected)


@pytest.mark.parametrize("filtered", [False, True])
def test_start_of_week_counts_one_day(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    optimizations: frozenset[DataflowPlanOptimization],
    filtered: bool,
) -> None:
    """The value at the start of a week covers Monday only, also when the metric is grouped by week."""
    manifest = simple_semantic_manifest.copy(deep=True)
    manifest.metrics.append(
        PydanticMetric.parse_obj(
            {
                "name": "bookings_on_monday",
                "type": "derived",
                "type_params": {"expr": "bookings", "metrics": [{"name": "bookings", "offset_to_grain": "week"}]},
            }
        )
    )
    engine = MetricFlowEngine(
        semantic_manifest_lookup=SemanticManifestLookup(manifest), sql_client=it_helpers.sql_client
    )
    actual = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_on_monday"],
            group_by_names=["metric_time__week"],
            where_constraints=["{{ TimeDimension('metric_time', 'day') }} = '2020-03-04'"] if filtered else [],
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    if actual is None:
        pytest.fail("Expected bookings for the start of the week")
    expected = it_helpers.sql_client.query(
        f"""
        SELECT date_trunc('week', ds) AS metric_time__week, count(*) AS bookings_on_monday
        FROM {it_helpers.source_schema}.fct_bookings
        WHERE isodow(ds) = 1 {"AND ds = '2020-03-02'" if filtered else ""}
        GROUP BY 1
        """
    )
    if not expected.rows:
        pytest.fail("The test data needs bookings on a Monday")
    assert_data_tables_equal(actual, expected)


@pytest.mark.parametrize("reverse", [False, True])
def test_period_intersection_after_filter(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization], reverse: bool
) -> None:
    """January's part of a week starting in December uses January's month start."""
    groups = ["metric_time__week", "metric_time__month"]
    actual = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_at_start_of_month"],
            group_by_names=groups[::-1] if reverse else groups,
            where_constraints=[
                # The second week column must not be confused with the calendar anchor.
                "{{ TimeDimension('metric_time', 'day') }} = '2020-01-02' "
                "AND {{ TimeDimension('booking__paid_at', 'week') }} IS NOT NULL"
            ],
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT TIMESTAMP '2019-12-30' AS metric_time__week, TIMESTAMP '2020-01-01' AS metric_time__month,
               count(*) AS bookings_at_start_of_month
        FROM {it_helpers.source_schema}.fct_bookings WHERE ds = '2020-01-01' AND paid_at IS NOT NULL
        """
    )
    assert_data_tables_equal(actual, expected)


def test_grouped_fill_checks_missing_dimension(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    optimizations: frozenset[DataflowPlanOptimization],
) -> None:
    """A day with no instant bookings should not introduce a null instant group."""
    engine = _lagged_engine(it_helpers, simple_semantic_manifest, "bookings_fill_nulls_with_0")
    day = "{{ TimeDimension('metric_time', 'day') }} = '2019-12-10'"
    instant = "{{ Dimension('booking__is_instant') }}"
    listing = "{{ Entity('listing') }} IS NOT NULL"
    for filters in (
        [day, instant],
        [f"{day} AND {instant}"],
        [day, instant, listing],
        [f"{day} AND {instant}", listing],
        [day, f"{instant} AND {listing}"],
        [f"{day} AND {instant} AND {listing}"],
    ):
        actual = engine.query(
            MetricFlowQueryRequest.create(
                metric_names=["lagged_metric"],
                group_by_names=["metric_time__month", "booking__is_instant"],
                where_constraints=filters,
                dataflow_plan_optimizations=optimizations,
            )
        ).result_df
        assert actual is not None
        assert len(actual.rows) == 0


@pytest.mark.parametrize("filter_grain", ["day", "month"])
def test_filled_lag_requires_an_existing_hidden_value(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    optimizations: frozenset[DataflowPlanOptimization],
    filter_grain: str,
) -> None:
    """Fill gaps for qualifying listings, but never invent a listing absent from the source."""
    engine = _lagged_engine(it_helpers, simple_semantic_manifest, "bookings_fill_nulls_with_0")
    date = f"{{{{ TimeDimension('metric_time', '{filter_grain}') }}}} = '2020-02-01'"
    missing = "{{ Entity('listing') }} = 'no-such-listing'"
    for filters in ([date, missing], [f"{date} AND {missing}"]):
        actual = engine.query(
            MetricFlowQueryRequest.create(
                metric_names=["lagged_metric"],
                group_by_names=["metric_time__day"],
                where_constraints=filters,
                dataflow_plan_optimizations=optimizations,
            )
        ).result_df
        assert actual is not None
        assert len(actual.rows) == 0


@pytest.mark.parametrize("period_start", [False, True])
def test_offset_non_aggregation_calendar(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    optimizations: frozenset[DataflowPlanOptimization],
    period_start: bool,
) -> None:
    """Look up payment dates on the original facts before picking period anchors or filling gaps."""
    engine = _lagged_engine(it_helpers, simple_semantic_manifest, "bookings_fill_nulls_with_0")
    metric_name = "bookings_at_start_of_month" if period_start else "lagged_metric"
    day = "{{ TimeDimension('metric_time', 'day') }} = '2020-01-03'"
    paid = "{{ TimeDimension('booking__paid_at', 'alien_day') }} IS NOT NULL"
    source_dates = "BETWEEN '2020-01-01' AND '2020-01-31'" if period_start else "= '2020-01-01'"
    expected = it_helpers.sql_client.query(
        f"""
        SELECT TIMESTAMP '2020-01-01' AS metric_time__month, count(*) AS {metric_name}
        FROM {it_helpers.source_schema}.fct_bookings b
        JOIN {it_helpers.source_schema}.mf_time_spine s ON b.paid_at = s.ds
        WHERE b.ds {source_dates} AND s.alien_day IS NOT NULL
        """
    )
    actual = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=[metric_name],
            group_by_names=["metric_time__month"],
            where_constraints=[f"{day} AND {paid}"],
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    assert_data_tables_equal(actual, expected)


@pytest.mark.parametrize("operator", ["AND", "OR"])
def test_offset_fill_hidden_value_existence(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    optimizations: frozenset[DataflowPlanOptimization],
    operator: str,
) -> None:
    """Look for a qualifying hidden tuple without multiplying calendar rows by all listings."""
    engine = _lagged_engine(it_helpers, simple_semantic_manifest, "bookings_fill_nulls_with_0")
    day = "{{ TimeDimension('metric_time', 'day') }} = '2019-12-10'"
    listing = "{{ Entity('listing') }} = 'l3141592'"
    query = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["lagged_metric"],
            group_by_names=["metric_time__day"],
            time_constraint_start=datetime.datetime(2019, 12, 9),
            time_constraint_end=datetime.datetime(2019, 12, 15),
            where_constraints=[f"{day} {operator} {listing}"],
            dataflow_plan_optimizations=optimizations,
        )
    )
    expected = it_helpers.sql_client.query(
        f"""
        SELECT s.ds AS metric_time__day, count(b.ds) AS lagged_metric
        FROM {it_helpers.source_schema}.mf_time_spine s
        LEFT JOIN {it_helpers.source_schema}.fct_bookings b ON s.ds = b.ds + INTERVAL 2 DAY
          AND (s.ds = '2019-12-10' {operator} b.listing_id = 'l3141592')
        WHERE s.ds BETWEEN '2019-12-09' AND '2019-12-15' AND EXISTS (
            SELECT 1 FROM {it_helpers.source_schema}.fct_bookings d
            WHERE s.ds = '2019-12-10' {operator} d.listing_id = 'l3141592'
        ) GROUP BY 1
        """
    )
    assert query.result_df is not None
    assert_data_tables_equal(query.result_df, expected)
    assert "SEMI JOIN" in query.sql.upper()
    assert "CROSS JOIN" not in query.sql.upper()
