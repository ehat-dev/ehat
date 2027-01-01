from __future__ import annotations

import datetime as dt
import logging
from typing import Optional

import pytest
from ehat_semantics.errors.error_classes import UnableToSatisfyQueryError
from ehat_semantics.specs.query_param_implementations import TimeDimensionParameter

from ehat.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from ehat.sql.optimizer.optimization_levels import SqlOptimizationLevel
from ehat_semantic_interfaces.implementations.metric import PydanticMetric, PydanticMetricTimeWindow
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from ehat_semantic_interfaces.implementations.time_spine import PydanticTimeSpineCustomGranularityColumn
from ehat_semantic_interfaces.type_enums import TimeGranularity
from ehat_semantic_interfaces.type_enums.date_part import DatePart
from tests_ehat.fixtures.manifest_fixtures import EhatEngineTestFixture
from tests_ehat.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)

pytestmark = [
    pytest.mark.duckdb_only,
    pytest.mark.parametrize("level", (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5)),
]


@pytest.mark.parametrize(
    "predicate",
    [
        "{{ TimeDimension('metric_time', 'year') }} = '2020-01-01'",
        "{{ TimeDimension('metric_time', 'day', date_part_name='year') }} = 2020",
        "{{ TimeDimension('booking__paid_at', 'alien_day') }} IS NOT NULL",
    ],
)
def test_shifted_calendar_filters(
    it_helpers: IntegrationTestHelpers, level: SqlOptimizationLevel, predicate: str
) -> None:
    """Truncate shifted labels to the year, but map unrelated payment dates independently."""
    result = it_helpers.ehat_engine.query(
        EhatQueryRequest.create(
            metric_names=("bookings_offset_one_alien_day",),
            group_by_names=("metric_time__alien_day",),
            order_by_names=("metric_time__alien_day",),
            where_constraints=(predicate,),
            sql_optimization_level=level,
        )
    ).result_df
    expected = ((dt.datetime(2020, 1, 3), 31), (dt.datetime(2020, 1, 4), 256))
    if result is None or result.rows != expected:
        pytest.fail(f"Expected {expected}, got {result}")


def test_bound_named_custom_offset(it_helpers: IntegrationTestHelpers, level: SqlOptimizationLevel) -> None:
    """Constrain the shifted label while retaining all bookings from its source period."""
    label = dt.datetime(2020, 1, 3)
    result = it_helpers.ehat_engine.query(
        EhatQueryRequest.create(
            metric_names=("bookings_offset_one_alien_day",),
            group_by_names=("booking__ds__alien_day",),
            time_constraint_start=label,
            time_constraint_end=label,
            sql_optimization_level=level,
        )
    ).result_df
    expected = ((label, 31),)
    if result is None or result.rows != expected:
        pytest.fail(f"Expected {expected}, got {result}")


@pytest.fixture(params=[1])
def hourly_custom_offset_engine(
    request: pytest.FixtureRequest,
    simple_semantic_manifest: PydanticSemanticManifest,
    it_helpers: IntegrationTestHelpers,
) -> EhatEngine:
    """Use a daily calendar to shift hourly facts."""
    manifest = simple_semantic_manifest.copy(deep=True)
    metric = next(item for item in manifest.metrics if item.name == "subdaily_offset_window_metric")
    # Keep the source hour visible when the request groups by an extracted part.
    metric.time_granularity = "hour"
    inputs = metric.type_params.metrics
    if not inputs:
        pytest.fail("Expected an input to the hourly fixture metric")
    inputs[0].offset_window = PydanticMetricTimeWindow(count=request.param, granularity="alien_day")
    return EhatEngineTestFixture.from_parameters(it_helpers.sql_client, manifest).ehat_engine


def test_bounded_hourly_custom_offset(hourly_custom_offset_engine: EhatEngine, level: SqlOptimizationLevel) -> None:
    """A shifted daily key must take precedence over the original, finer fact timestamp."""
    label = dt.datetime(2020, 1, 4)
    result = hourly_custom_offset_engine.query(
        EhatQueryRequest.create(
            metric_names=("subdaily_offset_window_metric",),
            group_by_names=("metric_time__alien_day",),
            time_constraint_start=label,
            time_constraint_end=label,
            sql_optimization_level=level,
        )
    ).result_df
    expected = ((label, 12),)
    if result is None or result.rows != expected:
        pytest.fail(f"Expected {expected}, got {result}")


def test_filter_finer_than_custom_offset(hourly_custom_offset_engine: EhatEngine, level: SqlOptimizationLevel) -> None:
    """The shifted day does not encode an hour. Never treat all facts as midnight."""
    with pytest.raises(UnableToSatisfyQueryError, match="finer than the day grain"):
        hourly_custom_offset_engine.query(
            EhatQueryRequest.create(
                metric_names=("subdaily_offset_window_metric",),
                group_by_names=("metric_time__day",),
                where_constraints=(
                    "EXTRACT(hour FROM {{ TimeDimension('user__archived_at', 'hour') }}) = 2 "
                    "AND {{ Dimension('user__home_state') }} IS NOT NULL",
                ),
                sql_optimization_level=level,
            )
        )


both_planners = pytest.mark.parametrize(
    "optimizations",
    [frozenset((DataflowPlanOptimization.SOURCE_SCAN,)), DataflowPlanOptimization.all_optimizations()],
    ids=["dfs", "passthrough"],
)


@pytest.mark.parametrize("hourly_custom_offset_engine", [0], indirect=True)
@both_planners
def test_zero_period_offset_by_hour(
    hourly_custom_offset_engine: EhatEngine,
    level: SqlOptimizationLevel,
    optimizations: frozenset[DataflowPlanOptimization],
) -> None:
    """A zero offset still joins on the calendar day and cannot distinguish the source hours."""
    with pytest.raises(UnableToSatisfyQueryError, match="finer than the day grain"):
        hourly_custom_offset_engine.query(
            EhatQueryRequest.create(
                metric_names=("subdaily_offset_window_metric",),
                group_by_names=("metric_time__hour",),
                dataflow_plan_optimizations=optimizations,
                sql_optimization_level=level,
            )
        )


@both_planners
def test_zero_period_offset_named_bounds(
    calendar_engine: EhatEngine, level: SqlOptimizationLevel, optimizations: frozenset[DataflowPlanOptimization]
) -> None:
    """Bound the physical day without exposing it alongside the requested booking day."""
    result = calendar_engine.query(
        EhatQueryRequest.create(
            metric_names=("current_period",),
            group_by_names=("booking__ds__day",),
            time_constraint_start=dt.datetime(2020, 1, 3),
            time_constraint_end=dt.datetime(2020, 1, 4),
            dataflow_plan_optimizations=optimizations,
            sql_optimization_level=level,
        )
    )
    expected = ((dt.datetime(2020, 1, 3), 1),)
    if result.result_df is None or result.result_df.rows != expected or "LEAD(" in result.sql.upper():
        pytest.fail(f"Expected {expected} without a window, got {result.result_df}")


@pytest.fixture
def calendar_engine(
    simple_semantic_manifest: PydanticSemanticManifest, it_helpers: IntegrationTestHelpers
) -> EhatEngine:
    """Shift the fixture bookings through both a date calendar and a string calendar."""
    manifest = simple_semantic_manifest.copy(deep=True)
    daily_spine = next(
        spine
        for spine in manifest.project_configuration.time_spines
        if spine.primary_column.time_granularity == TimeGranularity.DAY
    )
    daily_spine.custom_granularities = (
        *daily_spine.custom_granularities,
        PydanticTimeSpineCustomGranularityColumn(name="fiscal_quarter"),
    )
    manifest.metrics.append(
        PydanticMetric.parse_obj(
            {
                "name": "early_archives",
                "type": "derived",
                "type_params": {"expr": "archived_users", "metrics": [{"name": "archived_users"}]},
                "filter": {
                    "where_filters": [
                        {
                            "where_sql_template": "EXTRACT(hour FROM {{ TimeDimension('user__archived_at', 'hour') }}) = 2"
                        }
                    ]
                },
            }
        )
    )
    for name, source, count, grain in (
        ("current_period", "bookings", 0, "alien_day"),
        ("three_periods_ago", "bookings", 3, "alien_day"),
        ("filled_period", "bookings_fill_nulls_with_0", 1, "alien_day"),
        ("filled_quarter", "bookings_fill_nulls_with_0", 1, "fiscal_quarter"),
        ("nested_period", "bookings_offset_one_alien_day", 2, "day"),
        ("bookings_2_weeks_ago", "bookings", 2, "week"),
        ("archived_users_1_week_ago", "archived_users", 1, "week"),
        ("moved_ratio", "bookings_per_booker", 1, "alien_day"),
        ("shifted_ratio", "moved_ratio", 2, "day"),
        ("monthly_ratio", "moved_ratio", 1, "month"),
        ("custom_after_month", "bookings_1_month_ago", 1, "alien_day"),
        ("moved_early_archives", "early_archives", 1, "alien_day"),
        ("next_early_archives", "moved_early_archives", 1, "day"),
        ("moved_hours", "archived_users", 1, "alien_day"),
        ("next_day", "moved_hours", 1, "day"),
        ("next_hour", "moved_hours", 1, "hour"),
    ):
        manifest.metrics.append(
            PydanticMetric.parse_obj(
                {
                    "name": name,
                    "type": "derived",
                    "type_params": {
                        "expr": source,
                        "metrics": [{"name": source, "offset_window": {"count": count, "granularity": grain}}],
                    },
                }
            )
        )
    source = "bookings_offset_one_alien_day"
    manifest.metrics.append(
        PydanticMetric.parse_obj(
            {
                "name": "first_month_of_year",
                "type": "derived",
                "type_params": {"expr": source, "metrics": [{"name": source, "offset_to_grain": "year"}]},
            }
        )
    )
    return EhatEngineTestFixture.from_parameters(it_helpers.sql_client, manifest).ehat_engine


@pytest.mark.parametrize("metric", ["bookings_offset_one_alien_day", "filled_period"])
def test_filter_by_second_calendar(calendar_engine: EhatEngine, level: SqlOptimizationLevel, metric: str) -> None:
    """Look up a different calendar on the shifted physical day, even when grouping by the offset grain."""
    filters = (
        "{{ TimeDimension('metric_time', 'fiscal_quarter') }} = 'FQ4 2030'",
        "{{ TimeDimension('metric_time', 'year') }} = '2020-01-01'",
    )
    result = calendar_engine.query(
        EhatQueryRequest.create(
            metric_names=(metric,),
            group_by_names=("metric_time__alien_day",),
            where_constraints=filters,
            sql_optimization_level=level,
        )
    ).result_df
    expected = ((dt.datetime(2020, 1, 3), 31), (dt.datetime(2020, 1, 4), 15))
    if result is None or tuple(sorted(result.rows)) != expected:
        pytest.fail(f"Expected {expected}, got {result}")


def test_date_part_finer_than_custom_offset(
    simple_semantic_manifest: PydanticSemanticManifest, it_helpers: IntegrationTestHelpers, level: SqlOptimizationLevel
) -> None:
    """A weekly calendar cannot assign a shifted weekday to a daily booking."""
    manifest = simple_semantic_manifest.copy(deep=True)
    calendar = next(
        spine
        for spine in manifest.project_configuration.time_spines
        if spine.primary_column.time_granularity == TimeGranularity.DAY
    )
    calendar.primary_column.time_granularity = TimeGranularity.WEEK
    engine = EhatEngineTestFixture.from_parameters(it_helpers.sql_client, manifest).ehat_engine
    with pytest.raises(UnableToSatisfyQueryError, match="finer than the week grain"):
        engine.explain(
            EhatQueryRequest.create(
                metric_names=("bookings_offset_one_alien_day",),
                group_by=(TimeDimensionParameter("metric_time", date_part=DatePart.DOW),),
                sql_optimization_level=level,
            )
        )


def test_filled_period_bounds(calendar_engine: EhatEngine, level: SqlOptimizationLevel) -> None:
    """The physical dates for these two labels start in 2030 and 2040, not January 2020."""
    result = calendar_engine.query(
        EhatQueryRequest.create(
            metric_names=("filled_period",),
            group_by_names=("booking__ds__alien_day",),
            order_by_names=("booking__ds__alien_day",),
            time_constraint_start=dt.datetime(2020, 1, 4),
            time_constraint_end=dt.datetime(2020, 1, 5),
            sql_optimization_level=level,
        )
    ).result_df
    expected = ((dt.datetime(2020, 1, 4), 256), (dt.datetime(2020, 1, 5), 0))
    if result is None or result.rows != expected:
        pytest.fail(f"Expected {expected}, got {result}")


def test_partial_day_custom_offset(hourly_custom_offset_engine: EhatEngine, level: SqlOptimizationLevel) -> None:
    """A daily offset cannot represent a range selecting just four hours of a shifted day."""
    with pytest.raises(UnableToSatisfyQueryError, match="complete day periods"):
        hourly_custom_offset_engine.explain(
            EhatQueryRequest.create(
                metric_names=("subdaily_offset_window_metric",),
                group_by=(TimeDimensionParameter("metric_time", date_part=DatePart.DAY),),
                time_constraint_start=dt.datetime(2030, 1, 1, 2),
                time_constraint_end=dt.datetime(2030, 1, 1, 5),
                sql_optimization_level=level,
            )
        )


@pytest.mark.parametrize(
    "predicate",
    (
        "{{ TimeDimension('metric_time', 'year') }} = '2020-01-01'",
        "{{ TimeDimension('metric_time', 'day', date_part_name='year') }} = 2020",
    ),
)
def test_string_period_dates(calendar_engine: EhatEngine, level: SqlOptimizationLevel, predicate: str) -> None:
    """FQ1 2021 follows FQ4 2020 and starts in February 2020. Labels do not sort by date."""
    result = calendar_engine.query(
        EhatQueryRequest.create(
            metric_names=("filled_quarter",),
            group_by_names=("metric_time__fiscal_quarter",),
            order_by_names=("metric_time__fiscal_quarter",),
            time_constraint_start=dt.datetime(2020, 2, 1),
            time_constraint_end=dt.datetime(2021, 2, 1),
            where_constraints=(predicate,),
            sql_optimization_level=level,
        )
    ).result_df
    expected = (("FQ1 2021", 46), ("FQ2 2021", 172), ("FQ3 2021", 0), ("FQ4 2021", 0))
    if result is None or result.rows != expected:
        pytest.fail(f"Expected {expected}, got {result}")


def test_zero_period_offset(calendar_engine: EhatEngine, level: SqlOptimizationLevel) -> None:
    """Keep the original label and the first period's bookings without a lookahead window."""
    query = EhatQueryRequest.create(
        metric_names=("current_period",),
        group_by_names=("metric_time__alien_day",),
        where_constraints=("{{ TimeDimension('metric_time', 'year') }} = '2020-01-01'",),
        order_by_names=("metric_time__alien_day",),
        sql_optimization_level=level,
    )
    result = calendar_engine.query(query)
    if "LEAD(" in result.sql.upper():
        pytest.fail("A zero shift should not generate a window")
    expected = ((dt.datetime(2020, 1, 2), 31), (dt.datetime(2020, 1, 3), 256))
    if result.result_df is None or result.result_df.rows != expected:
        pytest.fail(f"Expected {expected}, got {result.result_df}")


def test_nested_custom_filter(
    it_helpers: IntegrationTestHelpers, calendar_engine: EhatEngine, level: SqlOptimizationLevel
) -> None:
    """Resolve the filtered label on the physical date after both shifts."""
    result = calendar_engine.query(
        EhatQueryRequest.create(
            metric_names=("nested_period",),
            group_by_names=("metric_time__month",),
            order_by_names=("metric_time__month",),
            where_constraints=("{{ TimeDimension('metric_time', 'alien_day') }} = '2020-01-04'",),
            sql_optimization_level=level,
        )
    ).result_df
    if result is None:
        pytest.fail(f"Unexpected result: {result}")
    expected = it_helpers.sql_client.query(
        f"""
        WITH calendar AS (
            SELECT ds, alien_day, dense_rank() OVER (ORDER BY alien_day) AS period_number,
                   row_number() OVER (PARTITION BY alien_day ORDER BY ds) AS day_number
            FROM {it_helpers.source_schema}.mf_time_spine
        )
        SELECT date_trunc('month', output_date.ds), count(*)
        FROM {it_helpers.source_schema}.fct_bookings b
        JOIN calendar original ON b.ds = original.ds
        JOIN calendar shifted ON shifted.period_number = original.period_number + 1
                             AND shifted.day_number = original.day_number
        JOIN calendar output_date ON output_date.ds = shifted.ds + INTERVAL 2 DAY
        WHERE output_date.alien_day = '2020-01-04'
        GROUP BY 1 ORDER BY 1
        """
    )
    if result.row_count != 7:
        pytest.fail(f"Unexpected result: {result}")
    if result.rows != expected.rows:
        pytest.fail(f"Unexpected result: {result}")


def test_lag_after_custom_offset_on_hourly_facts(calendar_engine: EhatEngine, level: SqlOptimizationLevel) -> None:
    """The outer shift starts at the shifted day, even though source hours remain available."""
    result = calendar_engine.query(
        EhatQueryRequest.create(
            metric_names=("next_day",),
            group_by_names=("metric_time__alien_day",),
            sql_optimization_level=level,
        )
    ).result_df
    if result is None:
        pytest.fail(f"Unexpected result: {result}")
    # The twelve Jan 1 events move to Jan 1, 2030 and then Jan 2, 2030. That period is labeled Jan 4.
    if result.rows != ((dt.datetime(2020, 1, 4), 12),):
        pytest.fail(f"Unexpected result: {result}")
    with pytest.raises(UnableToSatisfyQueryError, match="finer than the day grain"):
        calendar_engine.explain(
            EhatQueryRequest.create(
                metric_names=("next_hour",),
                group_by_names=("metric_time__alien_day",),
                sql_optimization_level=level,
            )
        )


@pytest.mark.parametrize(
    "metric, group, predicate, expected",
    [
        ("first_month_of_year", "month", "= '2030-02-03'", (dt.datetime(2030, 2, 1), 15)),
        ("shifted_ratio", "month", "BETWEEN '2030-01-03' AND '2030-01-20'", (dt.datetime(2030, 1, 1), 2.5)),
        ("shifted_ratio", "alien_day", "BETWEEN '2030-01-03' AND '2030-01-20'", (dt.datetime(2020, 1, 4), 2.5)),
        # March 28–31 all map back to Feb 28. Count each shifted booking just once.
        ("monthly_ratio", "month", "BETWEEN '2030-03-01' AND '2030-03-31'", (dt.datetime(2030, 3, 1), 54 / 34)),
    ],
)
def test_shifted_custom_period_filter(
    calendar_engine: EhatEngine,
    level: SqlOptimizationLevel,
    metric: str,
    group: str,
    predicate: str,
    expected: tuple[dt.datetime, float],
) -> None:
    """Keep the intermediate physical date separate from the outer period and its filters."""
    result = calendar_engine.query(
        EhatQueryRequest.create(
            metric_names=(metric,),
            group_by_names=(f"metric_time__{group}",),
            where_constraints=("{{ TimeDimension('metric_time', 'day') }} " + predicate,),
            sql_optimization_level=level,
        )
    ).result_df
    if result is None:
        pytest.fail(f"Unexpected result: {result}")
    if result.rows != (expected,):
        pytest.fail(f"Unexpected result: {result}")


@pytest.mark.parametrize(
    "metric, count",
    [
        # The standard shift moves December's 31 bookings into January before applying the calendar.
        ("custom_after_month", 31),
        # Only one archive passes the hour filter. No shifted day has to reproduce the source hour.
        ("next_early_archives", 1),
    ],
)
def test_custom_calendar_uses_shifted_input(
    calendar_engine: EhatEngine, level: SqlOptimizationLevel, metric: str, count: int
) -> None:
    """Apply the custom calendar to the preceding stage's dates and filtered facts."""
    result = calendar_engine.query(
        EhatQueryRequest.create(
            metric_names=(metric,),
            group_by_names=("metric_time__month",),
            where_constraints=("{{ TimeDimension('metric_time', 'month') }} = '2030-01-01'",),
            sql_optimization_level=level,
        )
    ).result_df
    if result is None:
        pytest.fail(f"Unexpected result: {result}")
    if result.rows != ((dt.datetime(2030, 1, 1), count),):
        pytest.fail(f"Unexpected result: {result}")


@pytest.mark.parametrize("group_by_name", ("metric_time__alien_day", "metric_time__year"))
def test_offset_past_last_period(calendar_engine: EhatEngine, level: SqlOptimizationLevel, group_by_name: str) -> None:
    """Leave out the 256 bookings that move past the last period in the calendar.

    The other 31 move into the last period. That period is shorter, so they have no matching day and no year.
    """
    result = calendar_engine.query(
        EhatQueryRequest.create(
            metric_names=("three_periods_ago",),
            group_by_names=(group_by_name,),
            sql_optimization_level=level,
        )
    ).result_df
    expected = {
        "metric_time__alien_day": ((dt.datetime(2020, 1, 5), 31),),
        "metric_time__year": ((None, 31),),
    }[group_by_name]
    if result is None or result.rows != expected:
        pytest.fail(f"Expected {expected}, got {result}")


@pytest.mark.parametrize("second_grain", (None, "day", "week", "month", "quarter", "year"))
@pytest.mark.parametrize(
    ("metric_name", "interval"), (("bookings_2_weeks_ago", "14 days"), ("bookings_1_month_ago", "1 month"))
)
def test_shift_by_custom_period(
    it_helpers: IntegrationTestHelpers,
    calendar_engine: EhatEngine,
    level: SqlOptimizationLevel,
    metric_name: str,
    interval: str,
    second_grain: Optional[str],
) -> None:
    """Each booking counts once, also in a week with days of two fiscal quarters."""
    group_by_names = ("metric_time__fiscal_quarter",) + ((f"metric_time__{second_grain}",) if second_grain else ())
    result = calendar_engine.query(
        EhatQueryRequest.create(
            metric_names=(metric_name,),
            group_by_names=group_by_names,
            order_by_names=group_by_names,
            sql_optimization_level=level,
        )
    ).result_df
    # By day, March 29 to 31 all look back to February 29. In longer periods, those bookings would count three times.
    join_condition = (
        f"days.ds - INTERVAL {interval} = DATE_TRUNC('day', bookings.ds)"
        if second_grain == "day"
        else f"days.ds = DATE_TRUNC('day', bookings.ds) + INTERVAL {interval}"
    )
    keys = "days.fiscal_quarter" + (f", DATE_TRUNC('{second_grain}', days.ds)" if second_grain else "")
    expected = it_helpers.sql_client.query(
        f"""
        SELECT {keys}, COUNT(*)
        FROM {it_helpers.source_schema}.mf_time_spine days
        JOIN {it_helpers.source_schema}.fct_bookings bookings ON {join_condition}
        GROUP BY {keys}
        ORDER BY {keys}
        """
    )
    if result is None or expected.row_count == 0 or result.rows != expected.rows:
        pytest.fail(f"Expected {expected.rows}, got {result and result.rows}")


def test_shift_hourly_rows_by_custom_period(calendar_engine: EhatEngine, level: SqlOptimizationLevel) -> None:
    """The calendar by hour ends on January 3, but the day is enough to find the fiscal quarter."""
    result = calendar_engine.query(
        EhatQueryRequest.create(
            metric_names=("archived_users_1_week_ago",),
            group_by_names=("metric_time__fiscal_quarter", "metric_time__week"),
            order_by_names=("metric_time__week",),
            sql_optimization_level=level,
        )
    ).result_df
    expected = (("FQ4 2020", dt.datetime(2020, 1, 6), 12),)
    if result is None or result.rows != expected:
        pytest.fail(f"Expected {expected}, got {result and result.rows}")
