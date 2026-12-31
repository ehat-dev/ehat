"""Result checks for filters and shifted calendar buckets in both evaluation planners."""

from __future__ import annotations

import datetime
import logging

import pytest
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from metricflow_semantics.specs.query_param_implementations import TimeDimensionParameter

from metricflow.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from metricflow_semantic_interfaces.type_enums import DatePart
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


def test_calendar_shift_by_week(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization]
) -> None:
    """Include partial weeks and count each booking once, on its date one month later."""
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
        SELECT date_trunc('week', ds + INTERVAL 1 MONTH) AS metric_time__week, count(*) AS bookings_1_month_ago
        FROM {it_helpers.source_schema}.fct_bookings
        WHERE ds + INTERVAL 1 MONTH BETWEEN '2019-12-30' AND '2020-04-05'
        GROUP BY 1
        """
    )
    assert_data_tables_equal(actual, expected)


@pytest.mark.parametrize("grain", ["week", "quarter", "year"])
def test_calendar_shift_keeps_every_month_end(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization], grain: str
) -> None:
    """January 29-31 land in February, and February 29 is not repeated on March 30 and 31."""
    actual = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_1_month_ago"],
            group_by_names=[f"metric_time__{grain}"],
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    if actual is None:
        pytest.fail("Expected bookings one month later.")
    expected = it_helpers.sql_client.query(
        f"""
        SELECT date_trunc('{grain}', ds + INTERVAL 1 MONTH) AS metric_time__{grain}, count(*) AS bookings_1_month_ago
        FROM {it_helpers.source_schema}.fct_bookings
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


@pytest.mark.parametrize("reverse", [False, True])
def test_filled_calendar_shift_across_month_boundary(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    optimizations: frozenset[DataflowPlanOptimization],
    reverse: bool,
) -> None:
    """Fill the empty February part of one week and keep both populated parts of the March/April week."""
    manifest = simple_semantic_manifest.copy(deep=True)
    bookings = next(metric for metric in manifest.metrics if metric.name == "bookings")
    bookings.type_params.join_to_timespine = True
    bookings.type_params.fill_nulls_with = 0
    engine = MetricFlowEngine(
        semantic_manifest_lookup=SemanticManifestLookup(manifest), sql_client=it_helpers.sql_client
    )
    keys = ("metric_time__week", "metric_time__month")
    actual = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_1_month_ago"],
            group_by_names=keys[::-1] if reverse else keys,
            time_constraint_start=datetime.datetime(2020, 2, 24),
            time_constraint_end=datetime.datetime(2020, 4, 5),
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    if actual is None:
        pytest.fail("Expected the filled week and month groups.")
    expected = it_helpers.sql_client.query(
        f"""
        SELECT date_trunc('week', spine.ds) AS metric_time__week,
               date_trunc('month', spine.ds) AS metric_time__month,
               count(b.ds) AS bookings_1_month_ago
        FROM {it_helpers.source_schema}.mf_time_spine AS spine
        LEFT JOIN {it_helpers.source_schema}.fct_bookings AS b ON spine.ds = b.ds + INTERVAL 1 MONTH
        WHERE spine.ds BETWEEN '2020-02-24' AND '2020-04-05'
        GROUP BY 1, 2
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


def test_bounded_calendar_shift(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization]
) -> None:
    """A month-grain February request must include all of January."""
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


def test_filtered_month_end_shift(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization]
) -> None:
    """March 29–31 must count the leap-day bookings once, even though all three dates map back to February 29."""
    actual = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_1_month_ago"],
            group_by_names=["metric_time__month"],
            where_constraints=["{{ TimeDimension('metric_time', 'day') }} BETWEEN '2020-03-29' AND '2020-03-31'"],
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert actual is not None
    expected = it_helpers.sql_client.query(
        f"""
        SELECT TIMESTAMP '2020-03-01' AS metric_time__month, count(*) AS bookings_1_month_ago
        FROM {it_helpers.source_schema}.fct_bookings WHERE ds = '2020-02-29'
        """
    )
    assert_data_tables_equal(actual, expected)


@pytest.mark.parametrize("march_only", [False, True])
def test_hidden_month_preserves_yearly_offset(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization], march_only: bool
) -> None:
    """Filtering output months must keep counting each booking once in a yearly total."""
    month = "{{ TimeDimension('metric_time', 'month') }}"
    predicate = f"{month} = '2020-03-01'" if march_only else f"({month} IS NULL OR {month} IS NOT NULL)"
    actual = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_1_month_ago"],
            group_by_names=["metric_time__year"],
            where_constraints=[predicate],
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    if actual is None:
        pytest.fail("Expected yearly bookings for the selected output months.")
    expected = it_helpers.sql_client.query(
        f"""
        SELECT date_trunc('year', ds + INTERVAL 1 MONTH) AS metric_time__year, count(*) AS bookings_1_month_ago
        FROM {it_helpers.source_schema}.fct_bookings
        {"WHERE date_trunc('month', ds + INTERVAL 1 MONTH) = '2020-03-01'" if march_only else ""}
        GROUP BY 1
        """
    )
    assert_data_tables_equal(actual, expected)


def test_mixed_filter_uses_shifted_month(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization]
) -> None:
    """The month belongs to the output calendar even when a fact predicate shares the filter."""
    month = "{{ TimeDimension('metric_time', 'month') }} = '2020-02-01'"
    instant = "{{ Dimension('booking__is_instant') }}"
    expected = it_helpers.sql_client.query(
        f"""
        SELECT year(spine.ds) AS metric_time__extract_year, count(*) AS bookings_1_month_ago
        FROM {it_helpers.source_schema}.mf_time_spine AS spine
        JOIN {it_helpers.source_schema}.fct_bookings AS b ON spine.ds - INTERVAL 1 MONTH = b.ds
        WHERE spine.ds BETWEEN '2020-02-01' AND '2020-02-29' AND b.is_instant
        GROUP BY 1
        """
    )
    for filters in ([month, instant], [f"{month} AND {instant}"]):
        actual = it_helpers.mf_engine.query(
            MetricFlowQueryRequest.create(
                metric_names=["bookings_1_month_ago"],
                group_by=(TimeDimensionParameter(name="metric_time", date_part=DatePart.YEAR),),
                where_constraints=filters,
                dataflow_plan_optimizations=optimizations,
            )
        ).result_df
        if actual is None:
            pytest.fail("Expected instant bookings for the shifted month.")
        assert_data_tables_equal(actual, expected)


@pytest.mark.parametrize("filter_form", ["all-days", "split", "combined", "month-split", "month-combined"])
def test_extracted_month_preserves_forward_shift(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization], filter_form: str
) -> None:
    """Filter shifted days before grouping, including leap-day bookings shifted to March 29."""
    day = "{{ TimeDimension('metric_time', 'day') }}"
    march_29 = f"{day} = '2020-03-29'"
    february = "{{ TimeDimension('metric_time', 'month') }} = '2020-02-01'"
    instant = "{{ Dimension('booking__is_instant') }}"
    leap_day = "WHERE ds = '2020-02-29' AND is_instant"
    january = "WHERE ds BETWEEN '2020-01-01' AND '2020-01-31' AND is_instant"
    filters, expected_filter = {
        "all-days": ([f"({day} IS NULL OR {day} IS NOT NULL)"], ""),
        "split": ([march_29, instant], leap_day),
        "combined": ([f"{march_29} AND {instant}"], leap_day),
        "month-split": ([february, instant], january),
        "month-combined": ([f"{february} AND {instant}"], january),
    }[filter_form]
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
        pytest.fail("Expected bookings grouped by month and extracted month.")
    expected = it_helpers.sql_client.query(
        f"""
        SELECT date_trunc('month', ds + INTERVAL 1 MONTH) AS metric_time__month,
               month(ds + INTERVAL 1 MONTH) AS metric_time__extract_month, count(*) AS bookings_1_month_ago
        FROM {it_helpers.source_schema}.fct_bookings
        {expected_filter}
        GROUP BY 1, 2
        """
    )
    assert_data_tables_equal(actual, expected)


def test_mixed_or_on_shifted_month(
    it_helpers: IntegrationTestHelpers, optimizations: frozenset[DataflowPlanOptimization]
) -> None:
    """Include all February output bookings and only instant bookings in other months."""
    actual = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["bookings_1_month_ago"],
            group_by_names=["metric_time__month"],
            where_constraints=[
                "{{ TimeDimension('metric_time', 'month') }} = '2020-02-01' OR {{ Dimension('booking__is_instant') }}"
            ],
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    if actual is None:
        pytest.fail("Expected bookings for the shifted month or instant bookings.")
    expected = it_helpers.sql_client.query(
        f"""
        SELECT date_trunc('month', ds + INTERVAL 1 MONTH) AS metric_time__month, count(*) AS bookings_1_month_ago
        FROM {it_helpers.source_schema}.fct_bookings
        WHERE ds BETWEEN '2020-01-01' AND '2020-01-31' OR is_instant
        GROUP BY 1
        """
    )
    assert_data_tables_equal(actual, expected)
