from __future__ import annotations

import datetime as dt
import logging

import pytest
from metricflow_semantics.filters.time_constraint import TimeRangeConstraint
from metricflow_semantics.query.query_parser import MetricFlowQueryParser
from metricflow_semantics.specs.query_param_implementations import TimeDimensionParameter

from metricflow.dataflow.builder.dataflow_plan_builder import DataflowPlanBuilder
from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest, OutputColumnOrderMode
from metricflow.plan_conversion.to_sql_plan.dataflow_to_sql import DataflowToSqlPlanConverter
from metricflow.plan_conversion.to_sql_plan.output_column_orderer import TypeGroupedOrderer
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from metricflow_semantic_interfaces.type_enums.date_part import DatePart
from tests_metricflow.fixtures.manifest_fixtures import MetricFlowEngineTestFixture
from tests_metricflow.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)

pytestmark = [pytest.mark.duckdb_only, pytest.mark.parametrize("level", SqlOptimizationLevel)]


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
    if result is None:
        pytest.fail("Expected query results")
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
    if result.row_count != (4 if filters else 120) or result.rows != expected.rows:
        pytest.fail(f"Shifted dates or counts differ from the ordinal join: {result.row_count} rows")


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
    if result is None:
        pytest.fail("Expected query results")
    expected = it_helpers.sql_client.query(
        f"""
        SELECT d.alien_day, d.ds, h.ts, nullif(count(u.archived_at), 0)
        FROM {it_helpers.source_schema}.mf_time_spine_hour h
        JOIN {it_helpers.source_schema}.mf_time_spine d ON date_trunc('day', h.ts) = d.ds
        LEFT JOIN {it_helpers.source_schema}.dim_users u ON h.ts = date_trunc('hour', u.archived_at)
        GROUP BY 1, 2, 3 ORDER BY h.ts
        """
    )
    if result.row_count != 168 or result.rows != expected.rows:
        pytest.fail(f"Expected seven days of matching calendar keys and counts, got {result.row_count} hours")


@pytest.fixture
def bounded_spine_engine(
    simple_semantic_manifest: PydanticSemanticManifest, it_helpers: IntegrationTestHelpers
) -> MetricFlowEngine:
    """Set the default grains to the source grains so the parser preserves the requested bounds."""
    manifest = simple_semantic_manifest.copy(deep=True)
    for metric in manifest.metrics:
        if metric.name == "subdaily_join_to_time_spine_metric":
            metric.time_granularity = "hour"
        elif metric.name == "bookings_fill_nulls_with_0":
            metric.time_granularity = "day"
    return MetricFlowEngineTestFixture.from_parameters(it_helpers.sql_client, manifest).metricflow_engine


@pytest.mark.parametrize(
    "key, expected",
    [
        (
            TimeDimensionParameter("user__archived_at", grain="hour", alias="archive_hour"),
            tuple((dt.datetime(2020, 1, 1, hour), 1) for hour in range(2, 6)),
        ),
        (TimeDimensionParameter("user__archived_at", date_part=DatePart.DAY), ((1, 4),)),
    ],
)
def test_bounded_named_hour(
    bounded_spine_engine: MetricFlowEngine,
    level: SqlOptimizationLevel,
    key: TimeDimensionParameter,
    expected: tuple[tuple[object, int], ...],
) -> None:
    """Bound the hourly spine to exactly the four requested hours, including both endpoints."""
    result = bounded_spine_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("subdaily_join_to_time_spine_metric",),
            group_by=(key,),
            time_constraint_start=dt.datetime(2020, 1, 1, 2),
            time_constraint_end=dt.datetime(2020, 1, 1, 5),
            sql_optimization_level=level,
        )
    ).result_df
    if key.alias and (result is None or result.column_names[0] != key.alias):
        pytest.fail(f"Expected the output alias {key.alias}, got {result}")
    if result is None or tuple(sorted(result.rows)) != expected:
        pytest.fail(f"Expected {expected} for {key}, got {result}")


@pytest.mark.parametrize(
    "keys, expected",
    [
        ((TimeDimensionParameter("user__archived_at", grain="day"),), (dt.datetime(2020, 1, 1), 4)),
        ((TimeDimensionParameter("user__archived_at", grain="alien_day"),), (dt.datetime(2020, 1, 3), 4)),
        (
            (
                TimeDimensionParameter("user__archived_at", date_part=DatePart.DAY),
                TimeDimensionParameter("user__archived_at", grain="month"),
            ),
            (1, dt.datetime(2020, 1, 1), 4),
        ),
    ],
)
def test_partial_day_on_daily_spine(
    it_helpers: IntegrationTestHelpers,
    query_parser: MetricFlowQueryParser,
    dataflow_plan_builder: DataflowPlanBuilder,
    dataflow_to_sql_converter: DataflowToSqlPlanConverter,
    level: SqlOptimizationLevel,
    keys: tuple[TimeDimensionParameter, ...],
    expected: tuple[object, ...],
) -> None:
    """Keep the midnight spine row while counting only the four events from 02:00 through 05:59."""
    query = query_parser.parse_and_validate_query(
        metric_names=("subdaily_join_to_time_spine_metric",), group_by=keys
    ).query_spec
    # Supply the resolved hourly range directly so calendar expansion in the parser cannot mask a missing spine row.
    query = query.with_time_range_constraint(
        TimeRangeConstraint(start_time=dt.datetime(2020, 1, 1, 2), end_time=dt.datetime(2020, 1, 1, 5, 59, 59))
    )
    client = it_helpers.sql_client
    plan = dataflow_to_sql_converter.convert_to_sql_plan(
        sql_engine_type=client.sql_engine_type,
        dataflow_plan_node=dataflow_plan_builder.build_plan(query).sink_node,
        optimization_level=level,
        output_column_orderer=TypeGroupedOrderer(query.input_spec_order),
    )
    statement = client.sql_plan_renderer.render_sql_plan(plan.sql_plan)
    result = client.query(statement.sql, statement.bind_parameter_set)
    if result.rows != (expected,):
        pytest.fail(f"Expected one group {expected} for {keys}, got {result.rows}")


@pytest.mark.parametrize(
    "key, expected",
    [
        (TimeDimensionParameter("metric_time", date_part=DatePart.DAY), ((1, 5), (2, 9))),
        (TimeDimensionParameter("metric_time", grain="alien_day"), ((dt.datetime(2020, 1, 3), 14),)),
    ],
)
def test_bound_spine_before_grouping(
    bounded_spine_engine: MetricFlowEngine,
    level: SqlOptimizationLevel,
    key: TimeDimensionParameter,
    expected: tuple[tuple[object, int], ...],
) -> None:
    """Neither a day number nor the custom label is the physical date to constrain."""
    result = bounded_spine_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("bookings_fill_nulls_with_0",),
            group_by=(key,),
            time_constraint_start=dt.datetime(2020, 1, 1),
            time_constraint_end=dt.datetime(2020, 1, 2),
            sql_optimization_level=level,
        )
    ).result_df
    if result is None or tuple(sorted(result.rows)) != expected:
        pytest.fail(f"Expected {expected} for {key}, got {result}")


def test_filled_named_day_part(bounded_spine_engine: MetricFlowEngine, level: SqlOptimizationLevel) -> None:
    """A day number has no grain. Include all twelve events across the explicitly bounded hours."""
    result = bounded_spine_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("subdaily_join_to_time_spine_metric",),
            group_by=(TimeDimensionParameter("user__archived_at", date_part=DatePart.DAY),),
            time_constraint_start=dt.datetime(2020, 1, 1),
            time_constraint_end=dt.datetime(2020, 1, 1, 23),
            sql_optimization_level=level,
        )
    ).result_df
    if result is None or result.rows != ((1, 12),):
        pytest.fail(f"Expected all twelve hourly events on day 1, got {result}")


def test_zero_custom_offset(
    it_helpers: IntegrationTestHelpers, simple_semantic_manifest: PydanticSemanticManifest, level: SqlOptimizationLevel
) -> None:
    """An unshifted custom calendar keeps the named day without computing a window."""
    manifest = simple_semantic_manifest.copy(deep=True)
    metric = next(item for item in manifest.metrics if item.name == "bookings_offset_one_alien_day")
    inputs = metric.type_params.metrics
    if not inputs or not inputs[0].offset_window:
        pytest.fail("Expected a custom offset on the fixture metric")
    inputs[0].offset_window.count = 0
    engine = MetricFlowEngineTestFixture.from_parameters(it_helpers.sql_client, manifest).metricflow_engine
    request = MetricFlowQueryRequest.create(
        metric_names=(metric.name,),
        group_by=(TimeDimensionParameter("booking__ds", grain="day", alias="booking_date"),),
        sql_optimization_level=level,
    )
    result = engine.query(request)
    expected = it_helpers.sql_client.query(
        f"SELECT ds, count(*) FROM {it_helpers.source_schema}.fct_bookings GROUP BY ds ORDER BY ds"
    )
    if (
        result.result_df is None
        or tuple(sorted(result.result_df.rows)) != expected.rows
        or result.result_df.column_names[0] != "booking_date"
    ):
        pytest.fail("Expected the unshifted dates and daily booking counts under the requested alias")
    if "LEAD(" in result.sql.upper():
        pytest.fail("Zero-period offsets must not compute a LEAD window")


def test_bounded_calendar_and_day_filter(it_helpers: IntegrationTestHelpers, level: SqlOptimizationLevel) -> None:
    """Resolve the calendar label and day number before dropping the physical dates used by the filters."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("subdaily_join_to_time_spine_metric",),
            group_by=(
                TimeDimensionParameter("user__archived_at", grain="hour", alias="archive_hour"),
                TimeDimensionParameter("metric_time", grain="alien_day"),
                TimeDimensionParameter("user__archived_at", grain="day"),
            ),
            output_column_order_mode=OutputColumnOrderMode.INPUT_ORDER,
            time_constraint_start=dt.datetime(2020, 1, 1),
            time_constraint_end=dt.datetime(2020, 1, 2),
            where_constraints=(
                "{{ TimeDimension('metric_time', 'alien_day') }} = '2020-01-03'",
                "{{ Dimension('user__archived_at').date_part('day') }} = 1",
            ),
            sql_optimization_level=level,
        )
    ).result_df
    expected = it_helpers.sql_client.query(
        f"""
        SELECT h.ts, d.alien_day, d.ds, nullif(count(u.archived_at), 0)
        FROM {it_helpers.source_schema}.mf_time_spine_hour h
        JOIN {it_helpers.source_schema}.mf_time_spine d ON date_trunc('day', h.ts) = d.ds
        LEFT JOIN {it_helpers.source_schema}.dim_users u ON h.ts = date_trunc('hour', u.archived_at)
        WHERE d.ds = '2020-01-01'
        GROUP BY 1, 2, 3 ORDER BY h.ts
        """
    )
    if result is None or result.row_count != 24 or tuple(sorted(result.rows)) != expected.rows:
        pytest.fail(f"Expected all 24 hours of January 1, got {result}")
