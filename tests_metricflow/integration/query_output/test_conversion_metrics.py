from __future__ import annotations

import datetime
import logging
from copy import deepcopy

import pytest
from _pytest.fixtures import FixtureRequest
from metricflow_semantics.errors.error_classes import UnableToSatisfyQueryError
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from metricflow_semantics.specs.query_param_implementations import TimeDimensionParameter
from metricflow_semantics.test_helpers.config_helpers import MetricFlowTestConfiguration

import metricflow
from metricflow.dataflow.optimizer.dataflow_optimizer_factory import DataflowPlanOptimization
from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
from metricflow.protocols.sql_client import SqlClient
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow_semantic_interfaces.implementations.filters.where_filter import (
    PydanticWhereFilter,
    PydanticWhereFilterIntersection,
)
from metricflow_semantic_interfaces.implementations.metric import (
    PydanticConversionTypeParams,
    PydanticMetric,
    PydanticMetricAggregationParams,
    PydanticMetricInput,
    PydanticMetricInputMeasure,
    PydanticMetricTimeWindow,
    PydanticMetricTypeParams,
)
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from metricflow_semantic_interfaces.transformations.replace_input_measures_with_simple_metrics_transformation import (
    ReplaceInputMeasuresWithSimpleMetricsTransformationRule,
)
from metricflow_semantic_interfaces.type_enums import ConversionCalculationType, MetricType
from metricflow_semantic_interfaces.type_enums.aggregation_type import AggregationType
from metricflow_semantic_interfaces.type_enums.date_part import DatePart
from tests_metricflow.integration.conftest import IntegrationTestHelpers
from tests_metricflow.snapshot_utils import assert_str_snapshot_equal

logger = logging.getLogger(__name__)


@pytest.mark.duckdb_only
@pytest.mark.parametrize("impossible", [False, True])
@pytest.mark.parametrize("legacy_measure", [True, False])
def test_conversion_event_filters(
    simple_semantic_manifest: PydanticSemanticManifest,
    it_helpers: IntegrationTestHelpers,
    impossible: bool,
    legacy_measure: bool,
) -> None:
    """Filter purchases on their own date and session before matching visits."""
    manifest = deepcopy(simple_semantic_manifest)
    metrics = {metric.name: metric for metric in manifest.metrics}
    rate = metrics["visit_buy_conversion_rate_7days"]
    params = rate.type_params.conversion_type_params
    assert params and params.conversion_metric
    sessions = "('missing')" if impossible else "('s1', 's14')"
    predicate = PydanticWhereFilterIntersection(
        where_filters=[PydanticWhereFilter(where_sql_template="{{ Entity('session_id') }} IN " + sessions)]
    )
    if legacy_measure:
        params.conversion_metric = None
        params.conversion_measure = PydanticMetricInputMeasure(name="buys", filter=predicate)
        ReplaceInputMeasuresWithSimpleMetricsTransformationRule.transform_model(manifest)
    else:
        params.conversion_metric.filter = predicate
    assert params.conversion_metric
    metrics[params.conversion_metric.name].filter = PydanticWhereFilterIntersection(
        where_filters=[PydanticWhereFilter(where_sql_template="{{ TimeDimension('buy__ds', 'day') }} < '2020-01-07'")]
    )
    engine = MetricFlowEngine(SemanticManifestLookup(manifest), it_helpers.sql_client)
    result = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=(rate.name,),
            where_constraints=("{{ Dimension('visit__referrer_id') }} IS NOT NULL",),
            group_by_names=("metric_time__day",),
            order_by_names=("metric_time__day",),
        )
    ).result_df
    assert result is not None
    # The Jan 2 purchase belongs to a Jan 1 visit. The same user bought again on Jan 7.
    assert result.rows == tuple(
        (datetime.datetime(2020, 1, day), 0.25 if day == 1 and not impossible else None)
        for day in (1, 2, 3, 4, 6, 7, 10, 12)
    )


@pytest.mark.duckdb_only
def test_joined_conversion_event_filter(
    simple_semantic_manifest: PydanticSemanticManifest, it_helpers: IntegrationTestHelpers
) -> None:
    """Both purchases from the California user count, without restricting the sixteen visits."""
    manifest = deepcopy(simple_semantic_manifest)
    rate = next(metric for metric in manifest.metrics if metric.name == "visit_buy_conversion_rate_7days")
    params = rate.type_params.conversion_type_params
    assert params and params.conversion_metric
    params.conversion_metric.filter = PydanticWhereFilterIntersection(
        where_filters=[PydanticWhereFilter(where_sql_template="{{ Dimension('user__home_state_latest') }} = 'CA'")]
    )
    engine = MetricFlowEngine(SemanticManifestLookup(manifest), it_helpers.sql_client)
    result = engine.query(MetricFlowQueryRequest.create(metric_names=(rate.name,))).result_df
    assert result is not None
    assert result.rows == ((2 / 16,),)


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
    manifest.metrics.append(
        PydanticMetric(
            name="prior_rate_by_session",
            type=MetricType.DERIVED,
            type_params=PydanticMetricTypeParams(
                expr="session",
                metrics=[
                    PydanticMetricInput(
                        name=rate,
                        alias="session",
                        offset_window=PydanticMetricTimeWindow(count=1, granularity="day"),
                    )
                ],
            ),
        )
    )
    return MetricFlowEngine(SemanticManifestLookup(manifest), it_helpers.sql_client)


@pytest.mark.duckdb_only
@pytest.mark.parametrize("level", SqlOptimizationLevel)
def test_offset_conversion_alias_matches_entity(
    offset_conversion_engine: MetricFlowEngine, level: SqlOptimizationLevel
) -> None:
    """The shifted expression must use the conversion rate even when its input alias names the session key."""
    groups = ("metric_time__day", "session")
    results = []
    for metric in ("prior_day_conversion_rate", "prior_rate_by_session"):
        result = offset_conversion_engine.query(
            MetricFlowQueryRequest.create(
                metric_names=(metric,), group_by_names=groups, order_by_names=groups, sql_optimization_level=level
            )
        ).result_df
        assert result is not None and any(row[-1] is not None for row in result.rows)
        results.append(result.rows)
    assert results[0] == results[1]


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
    assert result is not None
    assert result.column_names[0] == (time_key.alias or f"{time_key.name}__day")
    assert tuple(sorted(result.rows)) == (
        (datetime.datetime(2020, 1, 3), 0.5),
        (datetime.datetime(2020, 1, 4), pytest.approx(2 / 3)),
        (datetime.datetime(2020, 1, 5), None),
    )


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    "optimizations", [DataflowPlanOptimization.enabled_optimizations(), DataflowPlanOptimization.all_optimizations()]
)
@pytest.mark.parametrize("name", ["prior_day_conversion_rate", "prior_day_wrapped"])
@pytest.mark.parametrize("form", ["dimension", "split", "combined", "hidden_month"])
def test_offset_conversion_filter_after_attribution(
    offset_conversion_engine: MetricFlowEngine,
    optimizations: frozenset[DataflowPlanOptimization],
    name: str,
    form: str,
) -> None:
    """An output filter must not reassign the Jan 4 purchase to an earlier visit."""
    day = "{{ TimeDimension('metric_time', 'day') }} = '2020-01-03'"
    referrer = "{{ Dimension('visit__referrer_id') }} = 'fb_ad_3'"
    month = "{{ TimeDimension('metric_time', 'month') }} = '2020-01-01'"
    predicates = {
        "dimension": (referrer,),
        "split": (day, referrer),
        "combined": (day + " AND " + referrer,),
        "hidden_month": (month + " AND " + referrer,),
    }
    result = offset_conversion_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=(name,),
            dataflow_plan_optimizations=optimizations,
            group_by_names=("metric_time__day", "visit__referrer_id"),
            where_constraints=predicates[form],
        )
    ).result_df
    assert result is not None
    # The buyer returned through google_ad_1 on Jan 3, after the Jan 2 fb_ad_3 visit.
    assert result.rows == ((datetime.datetime(2020, 1, 3), "fb_ad_3", None),)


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
    assert result is not None
    expected = (
        (datetime.datetime(2020, 1, 2 + lag), 0.5),
        (datetime.datetime(2020, 1, 3 + lag), pytest.approx(2 / 3)),
    )
    assert result.rows == (expected if month == "2020-01-01" else ())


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
        ("prior_day_wrapped", "day", ("{{ Dimension('visit__referrer_id') }} = 'fb_ad_3'",)),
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
    with pytest.raises(UnableToSatisfyQueryError, match="aligned|grouped dimensions"):
        offset_conversion_engine.query(
            MetricFlowQueryRequest.create(
                metric_names=(name,),
                group_by_names=("metric_time__" + grain,),
                dataflow_plan_optimizations=optimizations,
                where_constraints=predicate,
            )
        )


@pytest.fixture
def filtered_conversion_manifest(simple_semantic_manifest: PydanticSemanticManifest) -> PydanticSemanticManifest:
    """Only count Jan 2 purchases, with filling enabled on both inputs."""
    manifest = deepcopy(simple_semantic_manifest)
    rate = next(
        metric for metric in manifest.metrics if metric.name == "visit_buy_conversion_rate_7days_fill_nulls_with_0"
    )
    params = rate.type_params.conversion_type_params
    assert params and params.conversion_metric
    params.conversion_metric.filter = PydanticWhereFilterIntersection(
        where_filters=[PydanticWhereFilter(where_sql_template="{{ TimeDimension('buy__ds', 'day') }} = '2020-01-02'")]
    )
    return manifest


@pytest.fixture
def filtered_conversion_engine(
    filtered_conversion_manifest: PydanticSemanticManifest, it_helpers: IntegrationTestHelpers
) -> MetricFlowEngine:
    """Build the filtered conversion with the default fills."""
    return MetricFlowEngine(SemanticManifestLookup(filtered_conversion_manifest), it_helpers.sql_client)


@pytest.mark.duckdb_only
@pytest.mark.parametrize("optimizations", [frozenset(), DataflowPlanOptimization.all_optimizations()])
def test_conversion_fill_uses_all_opportunity_dates(
    filtered_conversion_engine: MetricFlowEngine, optimizations: frozenset[DataflowPlanOptimization]
) -> None:
    """The purchase calendar has no visit month. A gap cannot add a second row with a NULL month."""
    day = datetime.datetime(2020, 1, 2)
    result = filtered_conversion_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversion_rate_7days_fill_nulls_with_0",),
            group_by_names=("metric_time__day", "visit__ds__month"),
            time_constraint_start=day,
            time_constraint_end=day,
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert result is not None
    assert result.rows == ((day, datetime.datetime(2020, 1, 1), 0.0),)


@pytest.mark.duckdb_only
@pytest.mark.parametrize("optimizations", [frozenset(), DataflowPlanOptimization.all_optimizations()])
def test_conversion_fill_preserves_payment_month(
    simple_semantic_manifest: PydanticSemanticManifest,
    it_helpers: IntegrationTestHelpers,
    optimizations: frozenset[DataflowPlanOptimization],
) -> None:
    """The Feb 29 booking was paid on Mar 1. Filling cannot synthesize a February payment."""
    manifest = deepcopy(simple_semantic_manifest)
    for name, date in (("ordered", "ds"), ("settled", "paid_at")):
        manifest.metrics.append(
            PydanticMetric(
                name=name,
                type=MetricType.SIMPLE,
                type_params=PydanticMetricTypeParams(
                    expr="guest_id",
                    metric_aggregation_params=PydanticMetricAggregationParams(
                        semantic_model="bookings_source", agg=AggregationType.COUNT_DISTINCT, agg_time_dimension=date
                    ),
                    join_to_timespine=name == "settled",
                    fill_nulls_with=0,
                ),
            )
        )
    rate = PydanticMetric(
        name="payment_rate",
        type=MetricType.CONVERSION,
        type_params=PydanticMetricTypeParams(
            conversion_type_params=PydanticConversionTypeParams(
                base_metric=PydanticMetricInput(name="ordered"),
                conversion_metric=PydanticMetricInput(name="settled"),
                entity="guest",
                window=PydanticMetricTimeWindow(count=2, granularity="day"),
            )
        ),
    )
    manifest.metrics.append(rate)
    day = datetime.datetime(2020, 2, 29)
    engine = MetricFlowEngine(SemanticManifestLookup(manifest), it_helpers.sql_client)
    result = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=(rate.name,),
            group_by_names=("metric_time__day", "booking__paid_at__month"),
            time_constraint_start=day,
            time_constraint_end=day,
            dataflow_plan_optimizations=optimizations,
        )
    ).result_df
    assert result is not None
    assert result.rows == ((datetime.datetime(2020, 3, 1), day, 1.0),)


@pytest.mark.duckdb_only
@pytest.mark.parametrize("use_where", [False, True])
def test_filtered_conversion_fill_respects_bounds(
    filtered_conversion_engine: MetricFlowEngine, use_where: bool
) -> None:
    """Filling a filtered numerator should not add dates outside the requested range."""
    result = filtered_conversion_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversion_rate_7days_fill_nulls_with_0",),
            group_by_names=("metric_time__day",),
            time_constraint_start=None if use_where else datetime.datetime(2020, 1, 1),
            time_constraint_end=None if use_where else datetime.datetime(2020, 1, 1),
            where_constraints=("{{ TimeDimension('metric_time', 'day') }} = '2020-01-01'",) if use_where else (),
        )
    ).result_df
    assert result is not None
    assert result.rows == ((datetime.datetime(2020, 1, 1), 0.25),)


@pytest.mark.duckdb_only
def test_filtered_conversion_fill_with_mixed_predicate(filtered_conversion_engine: MetricFlowEngine) -> None:
    """Filling must not introduce empty groups excluded by a combined date and dimension predicate."""
    result = filtered_conversion_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversion_rate_7days_fill_nulls_with_0",),
            group_by_names=("metric_time__day", "visit__referrer_id"),
            where_constraints=(
                "{{ TimeDimension('metric_time', 'day') }} = '2020-01-01' AND {{ Dimension('visit__referrer_id') }} = 'fb_ad_1'",
            ),
        )
    ).result_df
    assert result is not None
    assert result.rows == ((datetime.datetime(2020, 1, 1), "fb_ad_1", 1.0),)


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    "optimizations", [DataflowPlanOptimization.enabled_optimizations(), DataflowPlanOptimization.all_optimizations()]
)
@pytest.mark.parametrize("base_spine, fill", [(True, 0), (False, 7), (True, None)])
def test_filtered_conversion_group_domain(
    filtered_conversion_manifest: PydanticSemanticManifest,
    it_helpers: IntegrationTestHelpers,
    optimizations: frozenset[DataflowPlanOptimization],
    base_spine: bool,
    fill: int | None,
) -> None:
    """Keep each real referrer exactly once and fill a missing day only once."""
    metrics = {metric.name: metric for metric in filtered_conversion_manifest.metrics}
    rate = metrics["visit_buy_conversion_rate_7days_fill_nulls_with_0"]
    params = rate.type_params.conversion_type_params
    assert params and params.base_metric and params.conversion_metric
    metrics[params.base_metric.name].type_params.join_to_timespine = base_spine
    metrics[params.conversion_metric.name].type_params.fill_nulls_with = fill
    engine = MetricFlowEngine(SemanticManifestLookup(filtered_conversion_manifest), it_helpers.sql_client)
    result = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=(rate.name,),
            group_by_names=("metric_time__day", "visit__referrer_id"),
            order_by_names=("metric_time__day", "visit__referrer_id"),
            dataflow_plan_optimizations=optimizations,
            time_constraint_start=datetime.datetime(2020, 1, 2),
            time_constraint_end=datetime.datetime(2020, 1, 5),
        )
    ).result_df
    assert result is not None
    assert result.rows == tuple(
        (datetime.datetime(2020, 1, day), referrer, fill if referrer else None)
        for day, referrers in (
            (2, ("fb_ad_1", "fb_ad_3", "homepage_1", "user_2")),
            (3, ("fb_ad_1", "google_ad_1", "google_ad_2")),
            (4, ("google_ad_1",)),
            (5, (None,)),
        )
        for referrer in referrers
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_metric(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Test query against a conversion metric."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversion_rate",),
            group_by_names=("metric_time",),
            order_by_names=("metric_time",),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_metric_with_window(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Test query against a conversion metric with a window."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversion_rate_7days",),
            group_by_names=("metric_time",),
            order_by_names=("metric_time",),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_metric_with_categorical_filter(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Test query against a conversion metric with a categorical filter."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversion_rate",),
            group_by_names=("metric_time", "visit__referrer_id"),
            order_by_names=("metric_time", "visit__referrer_id"),
            where_constraints=("{{ Dimension('visit__referrer_id') }} = 'fb_ad_1'",),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_metric_with_time_constraint(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Test query against a conversion metric with a time constraint and categorical filter."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversion_rate",),
            group_by_names=("visit__referrer_id",),
            order_by_names=("visit__referrer_id",),
            where_constraints=("{{ Dimension('visit__referrer_id') }} = 'fb_ad_1'",),
            time_constraint_start=datetime.datetime(2020, 1, 1),
            time_constraint_end=datetime.datetime(2020, 1, 2),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_metric_with_window_and_time_constraint(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Test query against a conversion metric with a window, time constraint, and categorical filter."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversion_rate_7days",),
            group_by_names=(
                "metric_time",
                "visit__referrer_id",
            ),
            order_by_names=("metric_time", "visit__referrer_id"),
            where_constraints=("{{ Dimension('visit__referrer_id') }} = 'fb_ad_1'",),
            time_constraint_start=datetime.datetime(2020, 1, 1),
            time_constraint_end=datetime.datetime(2020, 1, 2),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_metric_with_filter_not_in_group_by(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Test query against a conversion metric with a filter that doesn't exist in group by."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversions",),
            time_constraint_start=datetime.datetime(2020, 1, 1),
            time_constraint_end=datetime.datetime(2020, 1, 1),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_metric_with_different_time_dimension_grains(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Test query against a conversion metric with a filter that doesn't exist in group by."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversion_rate_with_monthly_conversion",),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.duckdb_only
@pytest.mark.sql_engine_snapshot
def test_conversion_metric_with_metric_definition_filter(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Test query against a conversion metric that has a filter defined in the YAML metric definition."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversion_rate_with_filter",),
            group_by_names=("metric_time",),
            order_by_names=("metric_time",),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.sql_engine_snapshot
def test_conversion_metric_queried_with_its_conversion_input_metric(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """The conversion rate must not change when the conversion-side input metric is added.

    Regression test for a conversion overcount: the combined plan wrapped the
    conversion de-duplication sub-query in a shape the sub-query reducer collapsed,
    which inlined the generated-UUID de-duplication key into the window PARTITION BY
    and made every row its own partition. The window then kept fan-out duplicates and
    the conversion rate read high (0.75 where the standalone query reads 0.5).
    """
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("visit_buy_conversion_rate_7days", "buys_null_filled"),
        )
    )
    assert query_result.result_df is not None, "Unexpected empty result."

    assert_str_snapshot_equal(
        request=request,
        mf_test_configuration=mf_test_configuration,
        snapshot_id="query_output",
        snapshot_str=query_result.result_df.text_format(),
        sql_engine=sql_client.sql_engine_type,
    )


@pytest.mark.usefixtures("create_source_tables")
def test_conversion_count_without_fill_nulls_o5_matches_o1(
    caplog: pytest.LogCaptureFixture,
    simple_semantic_manifest: PydanticSemanticManifest,
    sql_client: SqlClient,
) -> None:
    """Tests that an ungrouped CONVERSIONS metric without fill_nulls_with runs at O5 without fallback and matches O1."""
    manifest_copy = deepcopy(simple_semantic_manifest)
    manifest_copy.metrics.append(
        PydanticMetric(
            name="visit_buy_conversions_no_fill",
            description="Conversion count without fill_nulls_with",
            type=MetricType.CONVERSION,
            type_params=PydanticMetricTypeParams(
                conversion_type_params=PydanticConversionTypeParams(
                    base_metric=PydanticMetricInput(name="visits"),
                    conversion_metric=PydanticMetricInput(name="buys"),
                    entity="user",
                    calculation=ConversionCalculationType.CONVERSIONS,
                )
            ),
        )
    )
    engine = MetricFlowEngine(
        semantic_manifest_lookup=SemanticManifestLookup(manifest_copy),
        sql_client=sql_client,
    )

    o5_request = MetricFlowQueryRequest.create(
        metric_names=("visit_buy_conversions_no_fill",),
        group_by_names=(),
        sql_optimization_level=SqlOptimizationLevel.O5,
    )
    o1_request = MetricFlowQueryRequest.create(
        metric_names=("visit_buy_conversions_no_fill",),
        group_by_names=(),
        sql_optimization_level=SqlOptimizationLevel.O1,
    )

    with caplog.at_level(logging.ERROR, logger=metricflow.__name__):
        o5_explain = engine.explain(o5_request)
        o5_result = engine.query(o5_request)
    assert len(caplog.records) == 0, f"Unexpected O5 fallback errors: {[r.getMessage() for r in caplog.records]}"
    assert "CROSS JOIN" not in o5_explain.sql_statement.sql

    o1_explain = engine.explain(o1_request)
    assert o5_explain.sql_statement.sql != o1_explain.sql_statement.sql

    o1_result = engine.query(o1_request)
    assert o5_result.result_df is not None
    assert o1_result.result_df is not None
    assert o5_result.result_df.rows == o1_result.result_df.rows
    assert o5_result.result_df.rows == ((8,),)


@pytest.mark.duckdb_only
@pytest.mark.parametrize("fill", [None, 0, 7])
def test_conversion_count_preserves_opportunities_and_fill(
    simple_semantic_manifest: PydanticSemanticManifest,
    it_helpers: IntegrationTestHelpers,
    fill: int | None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Only an ungrouped count can omit the separate opportunity aggregate."""
    manifest = deepcopy(simple_semantic_manifest)
    metrics = {metric.name: metric for metric in manifest.metrics}
    count = metrics["visit_buy_conversions"]
    params = count.type_params.conversion_type_params
    assert params and params.conversion_metric
    metrics[params.conversion_metric.name].type_params.fill_nulls_with = fill
    engine = MetricFlowEngine(SemanticManifestLookup(manifest), it_helpers.sql_client)

    # The Jan 4 purchase has two eligible visits. It belongs to Jan 3 only.
    cases: tuple[tuple[str | None, dict[int, int | None], int | None], ...] = (
        (None, {1: 2, 2: 2, 3: 2, 4: fill, 6: fill, 7: 1, 10: 1, 12: fill}, 8),
        ("google_ad_1", {3: 1, 4: fill, 10: 1}, 2),
        ("missing", {}, fill),
    )
    for level in (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5):
        for grouped in (False, True):
            groups = ("metric_time__day",) if grouped else ()
            for referrer, by_day, total in cases:
                query = MetricFlowQueryRequest.create(
                    metric_names=(count.name,),
                    group_by_names=groups,
                    order_by_names=groups,
                    where_constraints=(
                        ("{{ Dimension('visit__referrer_id') }} = '" + referrer + "'",) if referrer else ()
                    ),
                    sql_optimization_level=level,
                )
                result = engine.query(query)
                assert result.result_df is not None
                if grouped:
                    assert result.result_df.rows == tuple(
                        (datetime.datetime(2020, 1, day), value) for day, value in by_day.items()
                    )
                else:
                    assert "CROSS JOIN" not in result.sql
                    assert result.result_df.rows == ((total,),)
    assert not any(record.levelno >= logging.ERROR for record in caplog.records)


@pytest.mark.duckdb_only
def test_conversion_count_distinct_and_rate(
    simple_semantic_manifest: PydanticSemanticManifest,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Eight purchases by seven users convert sixteen visits, including repeated opportunities."""
    manifest = deepcopy(simple_semantic_manifest)
    metrics = {metric.name: metric for metric in manifest.metrics}
    count = metrics["visit_buy_conversions"]
    params = count.type_params.conversion_type_params
    assert params and params.conversion_metric
    purchases = metrics[params.conversion_metric.name].type_params
    assert purchases.metric_aggregation_params
    purchases.metric_aggregation_params.agg = AggregationType.COUNT_DISTINCT
    purchases.expr = "user_id"
    engine = MetricFlowEngine(SemanticManifestLookup(manifest), it_helpers.sql_client)
    for level in (SqlOptimizationLevel.O0, SqlOptimizationLevel.O5):
        distinct = engine.query(MetricFlowQueryRequest.create(metric_names=(count.name,), sql_optimization_level=level))
        assert distinct.result_df is not None
        assert distinct.result_df.rows == ((7,),)
        rate = it_helpers.mf_engine.query(
            MetricFlowQueryRequest.create(
                metric_names=("visit_buy_conversion_rate_7days",), sql_optimization_level=level
            )
        )
        assert rate.result_df is not None
        assert rate.result_df.rows == ((0.5,),)
