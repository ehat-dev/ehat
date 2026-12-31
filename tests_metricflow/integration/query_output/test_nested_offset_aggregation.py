"""Result checks for filters and shifted calendar buckets in both evaluation planners."""

from __future__ import annotations

import datetime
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

pytestmark = [
    pytest.mark.duckdb_only,
    pytest.mark.parametrize(
        "optimizations",
        [frozenset(), DataflowPlanOptimization.all_optimizations()],
        ids=["dfs", "passthrough"],
    ),
]


def test_nested_offset_hidden_dimension(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization]
) -> None:
    """The two included listings contribute to one result per day."""
    actual = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_offset_twice"],
            group_by_names=["metric_time__day"],
            where_constraints=["{{ Entity('listing') }} IN ('l3141592', 'l2718281')"],
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT ds + INTERVAL 7 DAY AS metric_time__day, 4 * count(*) AS bookings_offset_twice
        FROM {it_helpers.source_schema}.fct_bookings
        WHERE listing_id IN ('l3141592', 'l2718281')
        GROUP BY 1
        """
    )
    assert_data_tables_equal(actual, expected)


def _lagged_engine(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    metric_name: str,
    count: int = 2,
    grain: str = "day",
) -> MetricFlowEngine:
    manifest = simple_semantic_manifest.copy(deep=True)
    manifest.metrics.append(
        PydanticMetric.parse_obj(
            {
                "name": "lagged_metric",
                "type": "derived",
                "type_params": {
                    "expr": metric_name,
                    "metrics": [{"name": metric_name, "offset_window": {"count": count, "granularity": grain}}],
                },
            }
        )
    )
    return MetricFlowEngine(semantic_manifest_lookup=SemanticManifestLookup(manifest), sql_client=it_helpers.sql_client)


@pytest.mark.parametrize("combined", [True, False], ids=["combined", "separate"])
def test_grouped_filter_between_offsets(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    optimizations: frozenset[DataflowPlanOptimization],
    combined: bool,
) -> None:
    """The one-day lag selects February bookings before the two-day lag moves them into March."""
    day = "{{ TimeDimension('metric_time', 'day') }}"
    february = f"{day} BETWEEN '2020-02-01' AND '2020-02-29'"
    regular = "NOT {{ Dimension('booking__is_instant') }}"
    filters = [f"{february} AND {regular}"] if combined else [february, regular]
    manifest = simple_semantic_manifest.copy(deep=True)
    manifest.metrics.append(
        PydanticMetric.parse_obj(
            {
                "name": "february_bookings",
                "type": "derived",
                "filter": {"where_filters": [{"where_sql_template": predicate} for predicate in filters]},
                "type_params": {
                    "expr": "bookings",
                    "metrics": [{"name": "bookings", "offset_window": {"count": 1, "granularity": "day"}}],
                },
            }
        )
    )
    engine = _lagged_engine(it_helpers, manifest, "february_bookings")
    actual = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["lagged_metric"],
            group_by_names=["metric_time__day", "booking__is_instant"],
            where_constraints=[
                f"{day} BETWEEN '2020-03-01' AND '2020-03-04'",
                "{{ TimeDimension('metric_time', 'year') }} = '2020-01-01'",
            ],
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT ds + INTERVAL 3 DAY AS metric_time__day, is_instant AS booking__is_instant, count(*) AS lagged_metric
        FROM {it_helpers.source_schema}.fct_bookings
        WHERE ds + INTERVAL 1 DAY BETWEEN '2020-02-01' AND '2020-02-29' AND NOT is_instant
          AND ds + INTERVAL 3 DAY BETWEEN '2020-03-01' AND '2020-03-04'
        GROUP BY 1, 2
        """
    )
    assert_data_tables_equal(actual, expected)


@pytest.mark.parametrize("partial_month", [False, True])
def test_monthly_lag_of_ratio(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    optimizations: frozenset[DataflowPlanOptimization],
    partial_month: bool,
) -> None:
    """Shift bookings before counting distinct guests for the full or partial output month."""
    engine = _lagged_engine(it_helpers, simple_semantic_manifest, "bookings_per_booker")
    last_day = "2020-01-03" if partial_month else "2020-01-31"
    actual = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["lagged_metric"],
            group_by_names=["metric_time__month"],
            where_constraints=[f"{{{{ TimeDimension('metric_time', 'day') }}}} BETWEEN '2020-01-01' AND '{last_day}'"],
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT date_trunc('month', ds + INTERVAL 2 DAY) AS metric_time__month,
               count(*) / count(DISTINCT guest_id) AS lagged_metric
        FROM {it_helpers.source_schema}.fct_bookings
        WHERE ds + INTERVAL 2 DAY BETWEEN '2020-01-01' AND '{last_day}'
        GROUP BY 1
        """
    )
    assert len(actual.rows) == 1
    assert_data_tables_equal(actual, expected)


@pytest.mark.parametrize("last_day", ["2020-04-29", "2020-04-30"])
def test_repeated_calendar_shift(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    optimizations: frozenset[DataflowPlanOptimization],
    last_day: str,
) -> None:
    """February 29 contributes once to April, even when the filter includes April 30."""
    engine = _lagged_engine(it_helpers, simple_semantic_manifest, "bookings_1_month_ago", count=1, grain="month")
    actual = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["lagged_metric"],
            group_by_names=["metric_time__month"],
            where_constraints=[f"{{{{ TimeDimension('metric_time', 'day') }}}} BETWEEN '2020-04-01' AND '{last_day}'"],
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT TIMESTAMP '2020-04-01' AS metric_time__month, count(*) AS lagged_metric
        FROM {it_helpers.source_schema}.fct_bookings WHERE ds BETWEEN '2020-02-01' AND '2020-02-29'
        """
    )
    assert_data_tables_equal(actual, expected)


def test_nested_calendar_and_daily_offset(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    optimizations: frozenset[DataflowPlanOptimization],
) -> None:
    """Move each booking forward by a calendar month, then two days, before rolling up to the output month."""
    engine = _lagged_engine(it_helpers, simple_semantic_manifest, "bookings_1_month_ago")
    actual = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["lagged_metric"],
            group_by_names=["metric_time__month"],
            where_constraints=[
                "{{ TimeDimension('metric_time', 'month') }} = '2020-03-01' OR {{ Dimension('booking__is_instant') }}"
            ],
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT date_trunc('month', spine.ds) AS metric_time__month, count(*) AS lagged_metric
        FROM {it_helpers.source_schema}.mf_time_spine AS spine
        JOIN {it_helpers.source_schema}.fct_bookings AS b
          ON spine.ds = b.ds + INTERVAL 1 MONTH + INTERVAL 2 DAY
        WHERE date_trunc('month', spine.ds) = '2020-03-01' OR b.is_instant
        GROUP BY 1
        """
    )
    assert_data_tables_equal(actual, expected)


def test_cumulative_offset_with_bounds(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization]
) -> None:
    """A one-day output range still needs the full seven-day window from a week earlier."""
    actual = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["trailing_7_days_bookings_offset_1_week"],
            group_by_names=["metric_time__day"],
            time_constraint_start=datetime.datetime(2020, 1, 1),
            time_constraint_end=datetime.datetime(2020, 1, 1),
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT TIMESTAMP '2020-01-01' AS metric_time__day, count(*) AS trailing_7_days_bookings_offset_1_week
        FROM {it_helpers.source_schema}.fct_bookings WHERE ds BETWEEN '2019-12-19' AND '2019-12-25'
        """
    )
    assert_data_tables_equal(actual, expected)


def test_nested_cumulative_offset(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    optimizations: frozenset[DataflowPlanOptimization],
) -> None:
    """Apply both lags and the day filter before choosing the monthly cumulative value."""
    engine = _lagged_engine(it_helpers, simple_semantic_manifest, "trailing_7_days_bookings_offset_1_week")
    actual = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["lagged_metric"],
            group_by_names=["metric_time__month"],
            where_constraints=["{{ TimeDimension('metric_time', 'day') }} = '2020-01-03'"],
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT TIMESTAMP '2020-01-01' AS metric_time__month, count(*) AS lagged_metric
        FROM {it_helpers.source_schema}.fct_bookings WHERE ds BETWEEN '2019-12-19' AND '2019-12-25'
        """
    )
    assert_data_tables_equal(actual, expected)


def test_nested_offset_with_fill(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    optimizations: frozenset[DataflowPlanOptimization],
) -> None:
    """Do not recreate months outside the outer filter while filling missing values."""
    engine = _lagged_engine(it_helpers, simple_semantic_manifest, "bookings_growth_2_weeks_fill_nulls_with_0")
    actual = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["lagged_metric"],
            group_by_names=["metric_time__month"],
            where_constraints=["{{ TimeDimension('metric_time', 'month') }} = '2020-01-01'"],
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT TIMESTAMP '2020-01-01' AS metric_time__month,
               count(*) FILTER (WHERE ds + INTERVAL 2 DAY BETWEEN '2020-01-01' AND '2020-01-31')
               - count(*) FILTER (WHERE ds + INTERVAL 16 DAY BETWEEN '2020-01-01' AND '2020-01-31') AS lagged_metric
        FROM {it_helpers.source_schema}.fct_bookings
        """
    )
    assert_data_tables_equal(actual, expected)


def test_bounded_calendar_shift(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization]
) -> None:
    """A month-grain February request must include all of January, including its last two days."""
    actual = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_1_month_ago"],
            group_by_names=["metric_time__month"],
            time_constraint_start=datetime.datetime(2020, 2, 1),
            time_constraint_end=datetime.datetime(2020, 2, 29),
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT TIMESTAMP '2020-02-01' AS metric_time__month, count(*) AS bookings_1_month_ago
        FROM {it_helpers.source_schema}.fct_bookings WHERE ds BETWEEN '2020-01-01' AND '2020-01-31'
        """
    )
    assert_data_tables_equal(actual, expected)


@pytest.mark.parametrize("filtered", [False, True])
def test_nested_period_start(
    filtered: bool,
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    optimizations: frozenset[DataflowPlanOptimization],
) -> None:
    """The Monday anchor needs Saturday's month start after subtracting two days."""
    engine = _lagged_engine(it_helpers, simple_semantic_manifest, "bookings_at_start_of_month")
    actual = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["lagged_metric"],
            group_by_names=["metric_time__week"],
            where_constraints=["{{ TimeDimension('metric_time', 'day') }} = '2019-12-09'"] if filtered else [],
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT w.week_start AS metric_time__week, count(*) AS lagged_metric
        FROM (SELECT DISTINCT date_trunc('week', ds) AS week_start FROM {it_helpers.source_schema}.mf_time_spine) w
        JOIN {it_helpers.source_schema}.fct_bookings b ON date_trunc('month', w.week_start - INTERVAL 2 DAY) = b.ds
        {"WHERE w.week_start = '2019-12-09'" if filtered else ""}
        GROUP BY 1
        """
    )
    assert_data_tables_equal(actual, expected)


def test_monthly_lag_of_period_start(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    optimizations: frozenset[DataflowPlanOptimization],
) -> None:
    """A hidden day selects a month without narrowing its start-of-month input to one day."""
    engine = _lagged_engine(it_helpers, simple_semantic_manifest, "bookings_at_start_of_month", count=1, grain="month")
    expected = it_helpers.sql_client.query(
        f"""
        SELECT TIMESTAMP '2020-02-01' AS metric_time__month, count(*) AS lagged_metric
        FROM {it_helpers.source_schema}.fct_bookings WHERE ds BETWEEN '2020-01-01' AND '2020-01-31'
        """
    )
    for predicate in (
        "{{ TimeDimension('metric_time', 'month') }} = '2020-02-01'",
        "{{ TimeDimension('metric_time', 'day') }} BETWEEN '2020-02-01' AND '2020-02-29'",
    ):
        actual = engine.query(
            MetricFlowQueryRequest.create(
                metric_names=["lagged_metric"],
                group_by_names=["metric_time__month"],
                where_constraints=[predicate],
                dataflow_plan_optimizations=optimizations,
            )
        ).result_df
        assert actual is not None
        assert_data_tables_equal(actual, expected)


@pytest.mark.parametrize("time_key", ["booking__ds__day", "metric_time__alien_day"])
def test_bounded_nested_offset(
    it_helpers: IntegrationTestHelpers,
    optimizations: frozenset[DataflowPlanOptimization],
    time_key: str,
) -> None:
    """Bound the shifted dates before projecting a named key or a custom label."""
    actual = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_offset_twice"],
            group_by_names=[time_key],
            time_constraint_start=datetime.datetime(2020, 1, 1),
            time_constraint_end=datetime.datetime(2020, 3, 31),
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT {"s.ds" if time_key == "booking__ds__day" else "s.alien_day"} AS {time_key},
               4 * count(*) AS bookings_offset_twice
        FROM {it_helpers.source_schema}.mf_time_spine s
        JOIN {it_helpers.source_schema}.fct_bookings b ON s.ds - INTERVAL 7 DAY = b.ds
        WHERE s.ds BETWEEN '2020-01-01' AND '2020-03-31' GROUP BY 1
        """
    )
    assert_data_tables_equal(actual, expected)


def test_custom_payment_date_filter_before_offset(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    optimizations: frozenset[DataflowPlanOptimization],
) -> None:
    """Resolve the payment calendar once before shifting the booking date."""
    manifest = simple_semantic_manifest.copy(deep=True)
    manifest.metrics.append(
        PydanticMetric.parse_obj(
            {
                "name": "paid_bookings",
                "type": "derived",
                "type_params": {"expr": "bookings", "metrics": [{"name": "bookings"}]},
                "filter": "{{ TimeDimension('booking__paid_at', 'alien_day') }} IS NOT NULL",
            }
        )
    )
    engine = _lagged_engine(it_helpers, manifest, "paid_bookings")
    actual = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["lagged_metric"],
            group_by_names=["metric_time__month"],
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT date_trunc('month', b.ds + INTERVAL 2 DAY) AS metric_time__month, count(*) AS lagged_metric
        FROM {it_helpers.source_schema}.fct_bookings b
        JOIN {it_helpers.source_schema}.mf_time_spine s ON b.paid_at = s.ds
        WHERE s.alien_day IS NOT NULL GROUP BY 1
        """
    )
    assert_data_tables_equal(actual, expected)


def test_nested_fill_keeps_input_dimension_filter(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    optimizations: frozenset[DataflowPlanOptimization],
) -> None:
    """A dimension filter on a derived input must also exclude null groups added by filling."""
    manifest = simple_semantic_manifest.copy(deep=True)
    manifest.metrics.append(
        PydanticMetric.parse_obj(
            {
                "name": "instant_filled",
                "type": "derived",
                "filter": "{{ Dimension('booking__is_instant') }}",
                "type_params": {
                    "expr": "bookings_fill_nulls_with_0",
                    "metrics": [{"name": "bookings_fill_nulls_with_0"}],
                },
            }
        )
    )
    engine = _lagged_engine(it_helpers, manifest, "instant_filled")
    actual = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["lagged_metric"],
            group_by_names=["metric_time__month", "booking__is_instant"],
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT date_trunc('month', ds + INTERVAL 2 DAY) AS metric_time__month,
               is_instant AS booking__is_instant, count(*) AS lagged_metric
        FROM {it_helpers.source_schema}.fct_bookings WHERE is_instant GROUP BY ALL
        """
    )
    assert_data_tables_equal(actual, expected)

    # Non-instant bookings exist in history but cannot qualify a gap for this metric.
    day = "{{ TimeDimension('metric_time', 'day') }} = '2019-12-10'"
    regular = "NOT {{ Dimension('booking__is_instant') }}"
    for filters in ([day, regular], [f"{day} AND {regular}"]):
        result = engine.query(
            MetricFlowQueryRequest.create(
                metric_names=["lagged_metric"],
                group_by_names=["metric_time__month"],
                where_constraints=filters,
                dataflow_plan_optimizations=optimizations,
            )
        ).result_df
        assert result is not None
        assert result.row_count == 0
