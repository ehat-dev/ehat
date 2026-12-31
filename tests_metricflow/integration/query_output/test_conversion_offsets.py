from __future__ import annotations

import datetime
import logging
from copy import deepcopy

import pytest
from metricflow_semantics.errors.error_classes import UnableToSatisfyQueryError
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from metricflow_semantics.specs.query_param_implementations import TimeDimensionParameter

from metricflow.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow_semantic_interfaces.implementations.metric import (
    PydanticMetric,
    PydanticMetricInput,
    PydanticMetricTimeWindow,
    PydanticMetricTypeParams,
)
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from metricflow_semantic_interfaces.type_enums import MetricType
from metricflow_semantic_interfaces.type_enums.date_part import DatePart
from tests_metricflow.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)


@pytest.fixture
def offset_conversion_engine(
    simple_semantic_manifest: PydanticSemanticManifest, it_helpers: IntegrationTestHelpers
) -> MetricFlowEngine:
    """Add a derived metric that shifts a conversion with a seven-day attribution window."""
    manifest = deepcopy(simple_semantic_manifest)
    rate = "visit_buy_conversion_rate_7days"
    for name, source, grain, period in (
        ("wrapped_conversion", rate, None, None),
        ("prior_day_conversion_rate", rate, "day", None),
        ("prior_month_conversion_rate", rate, "month", None),
        ("prior_week_conversion_rate", rate, "week", None),
        ("prior_day_wrapped", "wrapped_conversion", "day", None),
        ("two_days_prior", "prior_day_conversion_rate", "day", None),
        ("start_of_month_wrapped", "wrapped_conversion", None, "month"),
    ):
        manifest.metrics.append(
            PydanticMetric(
                name=name,
                type=MetricType.DERIVED,
                type_params=PydanticMetricTypeParams(
                    expr=source,
                    metrics=[
                        PydanticMetricInput(
                            name=source,
                            offset_to_grain=period,
                            offset_window=PydanticMetricTimeWindow(count=1, granularity=grain) if grain else None,
                        )
                    ],
                ),
            )
        )
    return MetricFlowEngine(SemanticManifestLookup(manifest), it_helpers.sql_client)


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    "optimizations", [DataflowPlanOptimization.enabled_optimizations(), DataflowPlanOptimization.all_optimizations()]
)
@pytest.mark.parametrize("level", SqlOptimizationLevel)
@pytest.mark.parametrize("name", ["prior_day_conversion_rate", "prior_day_wrapped"])
@pytest.mark.parametrize(
    "time_key",
    [
        TimeDimensionParameter("metric_time", grain="day"),
        TimeDimensionParameter("visit__ds", grain="day"),
        TimeDimensionParameter("visit__ds", grain="day", alias="visit_day"),
    ],
)
def test_offset_conversion_rate(
    offset_conversion_engine: MetricFlowEngine,
    optimizations: frozenset[DataflowPlanOptimization],
    time_key: TimeDimensionParameter,
    name: str,
    level: SqlOptimizationLevel,
) -> None:
    """Shift the finished rate, retaining the previous day's visits and subsequent purchases."""
    result = offset_conversion_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=(name,),
            dataflow_plan_optimizations=optimizations,
            group_by=(time_key,),
            sql_optimization_level=level,
            time_constraint_start=datetime.datetime(2020, 1, 3),
            time_constraint_end=datetime.datetime(2020, 1, 5),
        )
    ).result_df
    if result is None or result.column_names[0] != (time_key.alias or f"{time_key.name}__day"):
        pytest.fail(f"Unexpected output for {time_key}: {result}")
    expected = (
        (datetime.datetime(2020, 1, 3), 0.5),
        (datetime.datetime(2020, 1, 4), pytest.approx(2 / 3)),
        (datetime.datetime(2020, 1, 5), None),
    )
    if tuple(sorted(result.rows)) != expected:
        pytest.fail(f"Expected shifted rates {expected}, got {result}")


@pytest.mark.duckdb_only
def test_offset_conversion_named_date(offset_conversion_engine: MetricFlowEngine) -> None:
    """A named date predicate selects the shifted day, leaving attribution unrestricted."""
    result = offset_conversion_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("prior_day_conversion_rate",),
            group_by_names=("visit__ds__day",),
            where_constraints=("{{ TimeDimension('visit__ds', 'day') }} = '2020-01-03'",),
        )
    ).result_df
    if result is None or result.rows != ((datetime.datetime(2020, 1, 3), 0.5),):
        pytest.fail(f"Expected the Jan 2 rate on Jan 3, got {result}")


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    "optimizations", [DataflowPlanOptimization.enabled_optimizations(), DataflowPlanOptimization.all_optimizations()]
)
@pytest.mark.parametrize("name", ["prior_day_conversion_rate", "prior_day_wrapped"])
@pytest.mark.parametrize("group_by_names", [("metric_time__day",), ("metric_time__day", "visit__referrer_id")])
@pytest.mark.parametrize("referrer", ["fb_ad_1", "fb_ad_2", "google_ad_1"])
def test_offset_conversion_dimension_filter(
    offset_conversion_engine: MetricFlowEngine,
    optimizations: frozenset[DataflowPlanOptimization],
    name: str,
    group_by_names: tuple[str, ...],
    referrer: str,
) -> None:
    """A one-day shift moves the filtered rate by a day and never changes its value."""
    unshifted, shifted = (
        offset_conversion_engine.query(
            MetricFlowQueryRequest.create(
                metric_names=(metric_name,),
                dataflow_plan_optimizations=optimizations,
                group_by_names=group_by_names,
                order_by_names=group_by_names,
                where_constraints=(
                    "{{ TimeDimension('metric_time', 'day') }} BETWEEN " + dates,
                    "{{ Dimension('visit__referrer_id') }} = '" + referrer + "'",
                ),
            )
        ).result_df
        for metric_name, dates in (
            ("visit_buy_conversion_rate_7days", "'2020-01-01' AND '2020-01-10'"),
            (name, "'2020-01-02' AND '2020-01-11'"),
        )
    )
    assert unshifted is not None and any(row[-1] for row in unshifted.rows)
    assert shifted is not None
    assert shifted.rows == tuple(
        (datetime.datetime.fromisoformat(str(row[0])) + datetime.timedelta(days=1), *row[1:]) for row in unshifted.rows
    )


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    "optimizations", [DataflowPlanOptimization.enabled_optimizations(), DataflowPlanOptimization.all_optimizations()]
)
@pytest.mark.parametrize(
    "name, groups, error",
    [
        (
            "prior_day_conversion_rate",
            (TimeDimensionParameter("metric_time", grain="month"),),
            "at least as fine as the offset",
        ),
        (
            "prior_week_conversion_rate",
            (TimeDimensionParameter("metric_time", grain="week"), TimeDimensionParameter("metric_time", grain="month")),
            "aligned",
        ),
        (
            "prior_week_conversion_rate",
            (
                TimeDimensionParameter("metric_time", grain="week"),
                TimeDimensionParameter("metric_time", date_part=DatePart.MONTH),
            ),
            "aligned",
        ),
        ("prior_day_conversion_rate", (TimeDimensionParameter("visit__ds", date_part=DatePart.DAY),), "aligned"),
        (
            "prior_week_conversion_rate",
            (TimeDimensionParameter("visit__ds", grain="week"), TimeDimensionParameter("metric_time", grain="month")),
            "aligned",
        ),
    ],
)
def test_unsupported_conversion_offset(
    offset_conversion_engine: MetricFlowEngine,
    name: str,
    groups: tuple[TimeDimensionParameter, ...],
    error: str,
    optimizations: frozenset[DataflowPlanOptimization],
) -> None:
    """Reject ambiguous shifted periods and unsupported bounds before rendering."""
    with pytest.raises(UnableToSatisfyQueryError, match=error):
        offset_conversion_engine.query(
            MetricFlowQueryRequest.create(
                metric_names=(name,),
                group_by=groups,
                dataflow_plan_optimizations=optimizations,
                time_constraint_start=datetime.datetime(2020, 1, 31),
                time_constraint_end=datetime.datetime(2020, 2, 3),
            )
        )


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    "optimizations", [DataflowPlanOptimization.enabled_optimizations(), DataflowPlanOptimization.all_optimizations()]
)
@pytest.mark.parametrize("name, lag", [("prior_day_wrapped", 1), ("two_days_prior", 2)])
@pytest.mark.parametrize("month", ["2020-01-01", "2020-02-01"])
def test_nested_conversion_offset(
    offset_conversion_engine: MetricFlowEngine,
    optimizations: frozenset[DataflowPlanOptimization],
    name: str,
    lag: int,
    month: str,
) -> None:
    """A hidden month filters the final shifted days, and only the final shift consumes the bounds."""
    result = offset_conversion_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=(name,),
            group_by_names=("metric_time__day",),
            order_by_names=("metric_time__day",),
            dataflow_plan_optimizations=optimizations,
            where_constraints=("{{ TimeDimension('metric_time', 'month') }} = '" + month + "'",),
            time_constraint_start=datetime.datetime(2020, 1, 2 + lag),
            time_constraint_end=datetime.datetime(2020, 1, 3 + lag),
        )
    ).result_df
    expected = (
        (datetime.datetime(2020, 1, 2 + lag), 0.5),
        (datetime.datetime(2020, 1, 3 + lag), pytest.approx(2 / 3)),
    )
    if result is None or result.rows != (expected if month == "2020-01-01" else ()):
        pytest.fail(f"Unexpected shifted rates for {month}: {result}")


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    "optimizations", [DataflowPlanOptimization.enabled_optimizations(), DataflowPlanOptimization.all_optimizations()]
)
@pytest.mark.parametrize(
    "name, grain, predicate",
    [
        ("start_of_month_wrapped", "month", ("{{ TimeDimension('metric_time', 'day') }} = '2020-01-03'",)),
        ("prior_day_wrapped", "month", ()),
        ("prior_month_conversion_rate", "month", ("{{ TimeDimension('metric_time', 'day') }} = '2020-02-03'",)),
        ("prior_month_conversion_rate", "month", ("{{ TimeDimension('metric_time', date_part_name='dow') }} = 1",)),
        ("prior_week_conversion_rate", "week", ("{{ TimeDimension('metric_time', 'month') }} = '2020-02-01'",)),
        (
            "prior_day_conversion_rate",
            "day",
            (
                "{{ TimeDimension('metric_time', 'day') }} = '2020-01-03' OR "
                "{{ Dimension('visit__referrer_id') }} = 'fb_ad_3'",
            ),
        ),
    ],
)
def test_unaligned_conversion_filter(
    offset_conversion_engine: MetricFlowEngine,
    optimizations: frozenset[DataflowPlanOptimization],
    name: str,
    grain: str,
    predicate: tuple[str, ...],
) -> None:
    """A filter cannot subdivide an already attributed rate."""
    with pytest.raises(UnableToSatisfyQueryError, match="aligned|separately"):
        offset_conversion_engine.query(
            MetricFlowQueryRequest.create(
                metric_names=(name,),
                group_by_names=("metric_time__" + grain,),
                dataflow_plan_optimizations=optimizations,
                where_constraints=predicate,
            )
        )
