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
from metricflow_semantic_interfaces.type_enums import DatePart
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
    for filters, source_filter in (
        ([january, instant], "date_trunc('month', ds) = '2019-12-01' AND is_instant"),
        ([f"{january} AND {instant}"], "date_trunc('month', ds) = '2019-12-01' AND is_instant"),
        ([f"{january} OR {instant}"], "date_trunc('month', ds) = '2019-12-01' OR is_instant"),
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


def test_calendar_shift_partial_month(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    optimizations: frozenset[DataflowPlanOptimization],
) -> None:
    """Selecting a few output dates must not admit a full source month."""
    engine = _lagged_engine(it_helpers, simple_semantic_manifest, "bookings_per_booker", count=1, grain="month")
    day = "{{ TimeDimension('metric_time', 'day') }} BETWEEN '2020-03-01' AND '2020-03-07'"
    instant = "{{ Dimension('booking__is_instant') }}"
    expected = it_helpers.sql_client.query(
        f"""
        SELECT date_trunc('month', spine.ds) AS metric_time__month, count(*) AS bookings_1_month_ago,
               count(*) / count(DISTINCT guest_id) AS lagged_metric
        FROM {it_helpers.source_schema}.mf_time_spine AS spine
        JOIN {it_helpers.source_schema}.fct_bookings AS b ON spine.ds - INTERVAL 1 MONTH = b.ds
        WHERE spine.ds BETWEEN '2020-03-01' AND '2020-03-07' AND b.is_instant
        GROUP BY 1
        """
    )
    for filters in ([day, instant], [f"{day} AND {instant}"]):
        actual = engine.query(
            MetricFlowQueryRequest.create(
                metric_names=["bookings_1_month_ago", "lagged_metric"],
                group_by_names=["metric_time__month"],
                where_constraints=filters,
                dataflow_plan_optimizations=optimizations,
            )
        ).result_df
        assert actual is not None
        assert_data_tables_equal(actual, expected)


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
    """Subtract two days first, then a calendar month, before rolling up to the output month."""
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
          ON spine.ds - INTERVAL 2 DAY - INTERVAL 1 MONTH = b.ds
        WHERE date_trunc('month', spine.ds) = '2020-03-01' OR b.is_instant
        GROUP BY 1
        """
    )
    assert_data_tables_equal(actual, expected)


def test_calendar_shift_by_week(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization]
) -> None:
    """Include partial weeks, even when the prior month has a different number of days."""
    actual = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_1_month_ago"],
            group_by_names=["metric_time__week"],
            time_constraint_start=datetime.datetime(2020, 1, 1),
            time_constraint_end=datetime.datetime(2020, 3, 31),
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT date_trunc('week', spine.ds) AS metric_time__week, count(*) AS bookings_1_month_ago
        FROM {it_helpers.source_schema}.mf_time_spine AS spine
        JOIN {it_helpers.source_schema}.fct_bookings AS b ON spine.ds - INTERVAL 1 MONTH = b.ds
        WHERE spine.ds BETWEEN '2019-12-30' AND '2020-04-05'
        GROUP BY 1
        """
    )
    assert_data_tables_equal(actual, expected)


@pytest.mark.parametrize("time_name", ["booking__ds", "metric_time"])
def test_bounded_weekly_calendar_shift(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization], time_name: str
) -> None:
    """The week bounds apply to the output days even when only the named date is shifted."""
    actual = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_1_month_ago"],
            group_by_names=[f"{time_name}__week"],
            time_constraint_start=datetime.datetime(2019, 12, 30),
            time_constraint_end=datetime.datetime(2020, 1, 5),
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT date_trunc('week', spine.ds) AS {time_name}__week, count(*) AS bookings_1_month_ago
        FROM {it_helpers.source_schema}.mf_time_spine AS spine
        JOIN {it_helpers.source_schema}.fct_bookings AS b ON spine.ds - INTERVAL 1 MONTH = b.ds
        WHERE spine.ds BETWEEN '2019-12-30' AND '2020-01-05'
        GROUP BY 1
        """
    )
    assert_data_tables_equal(actual, expected)


def test_offset_with_date_part(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization]
) -> None:
    """The shifted day of month subdivides the month and must not multiply the facts."""
    actual = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_1_month_ago"],
            group_by=(
                TimeDimensionParameter(name="metric_time", grain="month"),
                TimeDimensionParameter(name="metric_time", date_part=DatePart.DAY),
            ),
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT date_trunc('month', spine.ds) AS metric_time__month,
               day(spine.ds) AS metric_time__extract_day, count(*) AS bookings_1_month_ago
        FROM {it_helpers.source_schema}.mf_time_spine AS spine
        JOIN {it_helpers.source_schema}.fct_bookings AS b ON spine.ds - INTERVAL 1 MONTH = b.ds
        GROUP BY ALL
        """
    )
    assert_data_tables_equal(actual, expected)


def test_start_of_month_with_filter_day(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization]
) -> None:
    """A hidden day must not produce seven copies of the start-of-month bookings."""
    day = "{{ TimeDimension('metric_time', 'day') }} BETWEEN '2019-12-09' AND '2019-12-15'"
    listing = "{{ Entity('listing') }} IS NOT NULL"
    expected = it_helpers.sql_client.query(
        f"""
        SELECT TIMESTAMP '2019-12-09' AS metric_time__week, count(*) AS bookings_at_start_of_month
        FROM {it_helpers.source_schema}.fct_bookings WHERE ds = '2019-12-01' AND listing_id IS NOT NULL
        """
    )
    for filters in ([day, listing], [f"{day} AND {listing}"]):
        actual = it_helpers.mf_engine.query(
            MetricFlowQueryRequest.create(
                metric_names=["bookings_at_start_of_month"],
                group_by_names=["metric_time__week"],
                where_constraints=filters,
                dataflow_plan_optimizations=optimizations,
            )
        ).result_df
        assert actual is not None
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


def test_nested_period_start(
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
            where_constraints=["{{ TimeDimension('metric_time', 'day') }} = '2019-12-09'"],
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT TIMESTAMP '2019-12-09' AS metric_time__week, count(*) AS lagged_metric
        FROM {it_helpers.source_schema}.fct_bookings WHERE ds = '2019-12-01'
        """
    )
    assert_data_tables_equal(actual, expected)


def test_mixed_output_predicate_with_fill(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    optimizations: frozenset[DataflowPlanOptimization],
) -> None:
    """Include missing February dates with zero while excluding months outside the predicate."""
    engine = _lagged_engine(it_helpers, simple_semantic_manifest, "bookings_growth_2_weeks_fill_nulls_with_0")
    month = "{{ TimeDimension('metric_time', 'month') }} = '2020-02-01'"
    instant = "{{ Dimension('booking__is_instant') }}"
    expected = it_helpers.sql_client.query(
        f"""
        SELECT spine.ds AS metric_time__day,
               count(*) FILTER (WHERE ds2 = spine.ds - INTERVAL 2 DAY)
                 - count(*) FILTER (WHERE ds2 = spine.ds - INTERVAL 16 DAY) AS lagged_metric
        FROM {it_helpers.source_schema}.mf_time_spine AS spine
        LEFT JOIN (SELECT ds AS ds2 FROM {it_helpers.source_schema}.fct_bookings WHERE is_instant) b
          ON ds2 IN (spine.ds - INTERVAL 2 DAY, spine.ds - INTERVAL 16 DAY)
        WHERE date_trunc('month', spine.ds) = '2020-02-01'
        GROUP BY 1
        """
    )
    for filters in ([month, instant], [f"{month} AND {instant}"]):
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
    engine = _lagged_engine(it_helpers, simple_semantic_manifest, "bookings_growth_2_weeks_fill_nulls_with_0")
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
