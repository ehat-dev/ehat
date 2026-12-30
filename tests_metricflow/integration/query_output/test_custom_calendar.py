from __future__ import annotations

import datetime as dt
import logging

import pytest
from metricflow_semantics.errors.error_classes import UnableToSatisfyQueryError
from metricflow_semantics.specs.query_param_implementations import TimeDimensionParameter

from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest, OutputColumnOrderMode
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow_semantic_interfaces.implementations.metric import PydanticMetric, PydanticMetricTimeWindow
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from metricflow_semantic_interfaces.implementations.time_spine import PydanticTimeSpineCustomGranularityColumn
from metricflow_semantic_interfaces.type_enums import TimeGranularity
from metricflow_semantic_interfaces.type_enums.date_part import DatePart
from tests_metricflow.fixtures.manifest_fixtures import MetricFlowEngineTestFixture
from tests_metricflow.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)

pytestmark = [pytest.mark.duckdb_only, pytest.mark.parametrize("level", SqlOptimizationLevel)]


@pytest.mark.parametrize(
    "predicate",
    [
        "{{ TimeDimension('metric_time', 'year') }} = '2020-01-01'",
        "{{ TimeDimension('booking__paid_at', 'alien_day') }} IS NOT NULL",
    ],
)
def test_shifted_calendar_filters(
    it_helpers: IntegrationTestHelpers, level: SqlOptimizationLevel, predicate: str
) -> None:
    """Truncate shifted labels to the year, but map unrelated payment dates independently."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("bookings_offset_one_alien_day",),
            group_by_names=("metric_time__alien_day",),
            order_by_names=("metric_time__alien_day",),
            where_constraints=(predicate,),
            sql_optimization_level=level,
        )
    ).result_df
    assert result is not None
    assert result.rows == ((dt.datetime(2020, 1, 3), 31), (dt.datetime(2020, 1, 4), 256))


@pytest.mark.parametrize(
    "filters",
    [
        (),
        ("{{ TimeDimension('metric_time', 'alien_day') }} = '2020-01-03'",),
        (
            "{{ TimeDimension('booking__ds', 'alien_day') }} = '2020-01-03' AND {{ Dimension('booking__is_instant') }} IS NOT NULL",
        ),
    ],
)
def test_daily_custom_offset(
    it_helpers: IntegrationTestHelpers, level: SqlOptimizationLevel, filters: tuple[str, ...]
) -> None:
    """Match each booking day to the same ordinal day of the next custom period."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("bookings_offset_one_alien_day",),
            group_by_names=("metric_time__day",),
            order_by_names=("metric_time__day",),
            where_constraints=filters,
            sql_optimization_level=level,
        )
    ).result_df
    assert result is not None
    expected = it_helpers.sql_client.query(
        f"""
        WITH calendar AS (
            SELECT ds, alien_day, dense_rank() OVER (ORDER BY alien_day) AS period_number,
                   row_number() OVER (PARTITION BY alien_day ORDER BY ds) AS day_number
            FROM {it_helpers.source_schema}.mf_time_spine
        )
        SELECT shifted.ds, count(*)
        FROM {it_helpers.source_schema}.fct_bookings b
        JOIN calendar original ON b.ds = original.ds
        JOIN calendar shifted ON shifted.period_number = original.period_number + 1
                             AND shifted.day_number = original.day_number
        {"WHERE shifted.alien_day = '2020-01-03'" if filters else ""}
        GROUP BY shifted.ds ORDER BY shifted.ds
        """
    )
    assert result.row_count == (4 if filters else 120)
    assert result.rows == expected.rows


def test_custom_day_and_hour(it_helpers: IntegrationTestHelpers, level: SqlOptimizationLevel) -> None:
    """The custom mapping and explicit daily key share one projection from the hourly spine."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("subdaily_join_to_time_spine_metric",),
            group_by_names=("metric_time__alien_day", "metric_time__day", "metric_time__hour"),
            output_column_order_mode=OutputColumnOrderMode.INPUT_ORDER,
            order_by_names=("metric_time__hour",),
            sql_optimization_level=level,
        )
    ).result_df
    assert result is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT d.alien_day, d.ds, h.ts, nullif(count(u.archived_at), 0)
        FROM {it_helpers.source_schema}.mf_time_spine_hour h
        JOIN {it_helpers.source_schema}.mf_time_spine d ON date_trunc('day', h.ts) = d.ds
        LEFT JOIN {it_helpers.source_schema}.dim_users u ON h.ts = date_trunc('hour', u.archived_at)
        GROUP BY 1, 2, 3 ORDER BY h.ts
        """
    )
    assert result.row_count == 168
    assert result.rows == expected.rows


@pytest.mark.parametrize(
    "key, expected",
    [
        (
            TimeDimensionParameter("user__archived_at", grain="hour"),
            tuple((dt.datetime(2020, 1, 1, hour), 1) for hour in range(2, 6)),
        ),
        (TimeDimensionParameter("user__archived_at", date_part=DatePart.DAY), ((1, 4),)),
    ],
)
def test_bounded_named_hour(
    it_helpers: IntegrationTestHelpers,
    level: SqlOptimizationLevel,
    key: TimeDimensionParameter,
    expected: tuple[tuple[object, int], ...],
) -> None:
    """Bound the hourly spine to exactly the four requested hours, including both endpoints."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("subdaily_join_to_time_spine_metric",),
            group_by=(key,),
            time_constraint_start=dt.datetime(2020, 1, 1, 2),
            time_constraint_end=dt.datetime(2020, 1, 1, 5),
            sql_optimization_level=level,
        )
    ).result_df
    assert result is not None
    assert tuple(sorted(result.rows)) == expected


@pytest.mark.parametrize(
    "key, expected",
    [
        (TimeDimensionParameter("metric_time", date_part=DatePart.DAY), ((1, 5), (2, 9))),
        (TimeDimensionParameter("metric_time", grain="alien_day"), ((dt.datetime(2020, 1, 3), 14),)),
    ],
)
def test_bound_spine_before_grouping(
    it_helpers: IntegrationTestHelpers,
    level: SqlOptimizationLevel,
    key: TimeDimensionParameter,
    expected: tuple[tuple[object, int], ...],
) -> None:
    """Neither a day number nor the custom label is the physical date to constrain."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("bookings_fill_nulls_with_0",),
            group_by=(key,),
            time_constraint_start=dt.datetime(2020, 1, 1),
            time_constraint_end=dt.datetime(2020, 1, 2),
            sql_optimization_level=level,
        )
    ).result_df
    assert result is not None
    assert tuple(sorted(result.rows)) == expected


def test_bound_named_custom_offset(it_helpers: IntegrationTestHelpers, level: SqlOptimizationLevel) -> None:
    """Constrain the shifted label, not bookings on the same date as the label."""
    label = dt.datetime(2020, 1, 3)
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("bookings_offset_one_alien_day",),
            group_by_names=("booking__ds__alien_day",),
            time_constraint_start=label,
            time_constraint_end=label,
            sql_optimization_level=level,
        )
    ).result_df
    assert result is not None
    assert result.rows == ((label, 31),)


@pytest.fixture
def hourly_custom_offset_engine(
    simple_semantic_manifest: PydanticSemanticManifest, it_helpers: IntegrationTestHelpers
) -> MetricFlowEngine:
    """Use a daily calendar to shift hourly facts."""
    manifest = simple_semantic_manifest.copy(deep=True)
    metric = next(item for item in manifest.metrics if item.name == "subdaily_offset_window_metric")
    inputs = metric.type_params.metrics
    assert inputs
    inputs[0].offset_window = PydanticMetricTimeWindow(count=1, granularity="alien_day")
    return MetricFlowEngineTestFixture.from_parameters(it_helpers.sql_client, manifest).metricflow_engine


def test_bounded_hourly_custom_offset(
    hourly_custom_offset_engine: MetricFlowEngine, level: SqlOptimizationLevel
) -> None:
    """A shifted daily key must take precedence over the original, finer fact timestamp."""
    label = dt.datetime(2020, 1, 4)
    result = hourly_custom_offset_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("subdaily_offset_window_metric",),
            group_by_names=("metric_time__alien_day",),
            time_constraint_start=label,
            time_constraint_end=label,
            sql_optimization_level=level,
        )
    ).result_df
    assert result is not None
    assert result.rows == ((label, 12),)


def test_filter_finer_than_custom_offset(
    hourly_custom_offset_engine: MetricFlowEngine, level: SqlOptimizationLevel
) -> None:
    """The shifted day does not encode an hour. Never treat all facts as midnight."""
    with pytest.raises(UnableToSatisfyQueryError, match="finer than the day grain"):
        hourly_custom_offset_engine.query(
            MetricFlowQueryRequest.create(
                metric_names=("subdaily_offset_window_metric",),
                group_by_names=("metric_time__day",),
                where_constraints=(
                    "EXTRACT(hour FROM {{ TimeDimension('user__archived_at', 'hour') }}) = 2 "
                    "AND {{ Dimension('user__home_state') }} IS NOT NULL",
                ),
                sql_optimization_level=level,
            )
        )


@pytest.fixture
def calendar_engine(
    simple_semantic_manifest: PydanticSemanticManifest, it_helpers: IntegrationTestHelpers
) -> MetricFlowEngine:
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
        ("filled_period", "bookings_fill_nulls_with_0", 1, "alien_day"),
        ("filled_quarter", "bookings_fill_nulls_with_0", 1, "fiscal_quarter"),
        ("nested_period", "bookings_offset_one_alien_day", 2, "day"),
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
    return MetricFlowEngineTestFixture.from_parameters(it_helpers.sql_client, manifest).metricflow_engine


@pytest.mark.parametrize("apply_year_filter", [False, True])
@pytest.mark.parametrize("metric", ["bookings_offset_one_alien_day", "filled_period"])
def test_filter_by_second_calendar(
    calendar_engine: MetricFlowEngine, level: SqlOptimizationLevel, apply_year_filter: bool, metric: str
) -> None:
    """Look up a different calendar on the shifted physical day, even when grouping by the offset grain."""
    filters = ["{{ TimeDimension('metric_time', 'fiscal_quarter') }} = 'FQ4 2030'"]
    if apply_year_filter:
        filters.append("{{ TimeDimension('metric_time', 'year') }} = '2020-01-01'")
    result = calendar_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=(metric,),
            group_by_names=("metric_time__alien_day",),
            where_constraints=filters,
            sql_optimization_level=level,
        )
    ).result_df
    assert result is not None
    assert tuple(sorted(result.rows)) == ((dt.datetime(2020, 1, 3), 31), (dt.datetime(2020, 1, 4), 15))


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
    engine = MetricFlowEngineTestFixture.from_parameters(it_helpers.sql_client, manifest).metricflow_engine
    with pytest.raises(UnableToSatisfyQueryError, match="finer than the week grain"):
        engine.explain(
            MetricFlowQueryRequest.create(
                metric_names=("bookings_offset_one_alien_day",),
                group_by=(TimeDimensionParameter("metric_time", date_part=DatePart.DOW),),
                sql_optimization_level=level,
            )
        )


def test_filled_period_bounds(calendar_engine: MetricFlowEngine, level: SqlOptimizationLevel) -> None:
    """The physical dates for these two labels start in 2030 and 2040, not January 2020."""
    result = calendar_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("filled_period",),
            group_by_names=("booking__ds__alien_day",),
            order_by_names=("booking__ds__alien_day",),
            time_constraint_start=dt.datetime(2020, 1, 4),
            time_constraint_end=dt.datetime(2020, 1, 5),
            sql_optimization_level=level,
        )
    ).result_df
    assert result is not None
    assert result.rows == ((dt.datetime(2020, 1, 4), 256), (dt.datetime(2020, 1, 5), 0))


def test_filled_day_hidden_year(calendar_engine: MetricFlowEngine, level: SqlOptimizationLevel) -> None:
    """Only dates in 2020 may be filled, even though the source has bookings in multiple years."""
    year = "{{ TimeDimension('metric_time', 'year') }} = '2020-01-01'"
    dimension = "{{ Dimension('booking__is_instant') }} IS NOT NULL"
    for filters in ((year, dimension), (f"{year} AND {dimension}",)):
        result = calendar_engine.query(
            MetricFlowQueryRequest.create(
                metric_names=("filled_period",),
                group_by_names=("metric_time__day",),
                order_by_names=("metric_time__day",),
                where_constraints=filters,
                sql_optimization_level=level,
            )
        ).result_df
        assert result is not None
        # All matching facts shift to 2029 or later.
        assert result.rows == tuple((dt.datetime(2020, 1, 1) + dt.timedelta(days=i), 0) for i in range(366))


def test_partial_day_custom_offset(hourly_custom_offset_engine: MetricFlowEngine, level: SqlOptimizationLevel) -> None:
    """A daily offset cannot represent a range selecting just four hours of a shifted day."""
    with pytest.raises(UnableToSatisfyQueryError, match="complete day periods"):
        hourly_custom_offset_engine.explain(
            MetricFlowQueryRequest.create(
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
def test_string_period_dates(calendar_engine: MetricFlowEngine, level: SqlOptimizationLevel, predicate: str) -> None:
    """FQ1 2021 follows FQ4 2020 and starts in February 2020. Labels do not sort by date."""
    result = calendar_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("filled_quarter",),
            group_by_names=("metric_time__fiscal_quarter",),
            order_by_names=("metric_time__fiscal_quarter",),
            time_constraint_start=dt.datetime(2020, 2, 1),
            time_constraint_end=dt.datetime(2021, 2, 1),
            where_constraints=(predicate,),
            sql_optimization_level=level,
        )
    ).result_df
    assert result is not None
    assert result.rows == (("FQ1 2021", 46), ("FQ2 2021", 172), ("FQ3 2021", 0), ("FQ4 2021", 0))


def test_standard_shift_hidden_month(it_helpers: IntegrationTestHelpers, level: SqlOptimizationLevel) -> None:
    """A monthly lag grouped by a custom calendar must apply January to the shifted rows."""
    january = "{{ TimeDimension('metric_time', 'month') }} = '2020-01-01'"
    instant = "{{ Dimension('booking__is_instant') }}"
    for filters in ((january, instant), (f"{january} AND {instant}",)):
        result = it_helpers.mf_engine.query(
            MetricFlowQueryRequest.create(
                metric_names=("bookings_1_month_ago",),
                group_by_names=("metric_time__alien_day",),
                where_constraints=filters,
                sql_optimization_level=level,
            )
        ).result_df
        assert result is not None
        assert result.rows == ((dt.datetime(2020, 1, 3), 12),)


def test_nested_custom_filter(
    it_helpers: IntegrationTestHelpers, calendar_engine: MetricFlowEngine, level: SqlOptimizationLevel
) -> None:
    """Resolve the filtered label on the physical date after both shifts."""
    result = calendar_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("nested_period",),
            group_by_names=("metric_time__month",),
            order_by_names=("metric_time__month",),
            where_constraints=("{{ TimeDimension('metric_time', 'alien_day') }} = '2020-01-04'",),
            sql_optimization_level=level,
        )
    ).result_df
    assert result is not None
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
    assert result.row_count == 7
    assert result.rows == expected.rows


def test_period_start_hidden_custom_key(it_helpers: IntegrationTestHelpers, level: SqlOptimizationLevel) -> None:
    """A qualifying date selects the whole week, including a week crossing a custom boundary."""
    period = "{{ TimeDimension('metric_time', 'alien_day') }} = '2020-01-03'"
    dimension = "{{ Dimension('booking__is_instant') }} IS NOT NULL"
    expected = it_helpers.sql_client.query(
        f"""
        WITH weeks AS (
            SELECT DISTINCT date_trunc('week', ds) AS week_start
            FROM {it_helpers.source_schema}.mf_time_spine WHERE alien_day = '2020-01-03'
        )
        SELECT week_start, count(*)
        FROM weeks JOIN {it_helpers.source_schema}.fct_bookings b ON date_trunc('month', week_start) = b.ds
        WHERE b.is_instant IS NOT NULL
        GROUP BY 1 ORDER BY 1
        """
    )
    for filters in ((period, dimension), (f"{period} AND {dimension}",)):
        result = it_helpers.mf_engine.query(
            MetricFlowQueryRequest.create(
                metric_names=("bookings_at_start_of_month",),
                group_by_names=("metric_time__week",),
                order_by_names=("metric_time__week",),
                where_constraints=filters,
                sql_optimization_level=level,
            )
        ).result_df
        assert result is not None
        assert result.rows == expected.rows


def test_lag_after_custom_offset_on_hourly_facts(
    calendar_engine: MetricFlowEngine, level: SqlOptimizationLevel
) -> None:
    """The outer shift starts at the shifted day, even though source hours remain available."""
    result = calendar_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("next_day",),
            group_by_names=("metric_time__alien_day",),
            sql_optimization_level=level,
        )
    ).result_df
    assert result is not None
    # The twelve Jan 1 events move to Jan 1, 2030 and then Jan 2, 2030. That period is labeled Jan 4.
    assert result.rows == ((dt.datetime(2020, 1, 4), 12),)
    with pytest.raises(UnableToSatisfyQueryError, match="finer than the day grain"):
        calendar_engine.explain(
            MetricFlowQueryRequest.create(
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
    calendar_engine: MetricFlowEngine,
    level: SqlOptimizationLevel,
    metric: str,
    group: str,
    predicate: str,
    expected: tuple[dt.datetime, float],
) -> None:
    """Keep the intermediate physical date separate from the outer period and its filters."""
    result = calendar_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=(metric,),
            group_by_names=(f"metric_time__{group}",),
            where_constraints=("{{ TimeDimension('metric_time', 'day') }} " + predicate,),
            sql_optimization_level=level,
        )
    ).result_df
    assert result is not None
    assert result.rows == (expected,)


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
    calendar_engine: MetricFlowEngine, level: SqlOptimizationLevel, metric: str, count: int
) -> None:
    """Apply the custom calendar to the preceding stage's dates and filtered facts."""
    result = calendar_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=(metric,),
            group_by_names=("metric_time__month",),
            where_constraints=("{{ TimeDimension('metric_time', 'month') }} = '2030-01-01'",),
            sql_optimization_level=level,
        )
    ).result_df
    assert result is not None
    assert result.rows == ((dt.datetime(2030, 1, 1), count),)
