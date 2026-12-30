from __future__ import annotations

import datetime
import logging
from collections import Counter

import pytest
from _pytest.fixtures import FixtureRequest
from metricflow_semantics.errors.error_classes import InvalidQueryException
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from metricflow_semantics.query.query_parser import MetricFlowQueryParser
from metricflow_semantics.specs.query_param_implementations import MetricParameter, TimeDimensionParameter
from metricflow_semantics.test_helpers.config_helpers import MetricFlowTestConfiguration

from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
from metricflow.protocols.sql_client import SqlClient
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow_semantic_interfaces.implementations.filters.where_filter import (
    PydanticWhereFilter,
    PydanticWhereFilterIntersection,
)
from metricflow_semantic_interfaces.implementations.metric import PydanticMetric
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from metricflow_semantic_interfaces.test_utils import as_datetime
from metricflow_semantic_interfaces.transformations.replace_input_measures_with_simple_metrics_transformation import (
    ReplaceInputMeasuresWithSimpleMetricsTransformationRule,
)
from tests_metricflow.integration.conftest import IntegrationTestHelpers
from tests_metricflow.snapshot_utils import assert_str_snapshot_equal

logger = logging.getLogger(__name__)


@pytest.mark.sql_engine_snapshot
def test_simple_cumulative_metric(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Tests a query of a cumulative metric with a monthly window and a time constraint adjustment."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["trailing_2_months_revenue"],
            group_by_names=["metric_time"],
            order_by_names=["metric_time"],
            time_constraint_start=datetime.datetime(2020, 2, 1),
            time_constraint_end=datetime.datetime(2020, 4, 30),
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


@pytest.mark.parametrize("day_key", ["metric_time__day", "revenue_instance__ds__day"])
@pytest.mark.parametrize(
    "metric, start, expected",
    [
        ("trailing_2_months_revenue", "2020-04-01", (3000, 7000)),
        ("revenue_all_time", "2020-04-01", (8000, 12000)),
        ("revenue_mtd", "2021-01-03", (3000, 4000)),
    ],
)
def test_bounded_cumulative_history(
    it_helpers: IntegrationTestHelpers, day_key: str, metric: str, start: str, expected: tuple[int, int]
) -> None:
    """The first reported day includes earlier transactions, even when that day has no revenue."""
    first_day = as_datetime(start)
    second_day = first_day + datetime.timedelta(days=1)
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=[metric],
            group_by_names=[day_key],
            order_by_names=[day_key],
            time_constraint_start=first_day,
            time_constraint_end=second_day,
        )
    ).result_df
    assert result is not None
    assert result.rows == ((first_day, expected[0]), (second_day, expected[1]))


@pytest.mark.sql_engine_snapshot
def test_multiple_cumulative_metrics(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Tests a query with multiple cumulative metrics to ensure date selections align."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["revenue_all_time", "trailing_2_months_revenue"],
            group_by_names=["metric_time"],
            order_by_names=["metric_time"],
            time_constraint_start=datetime.datetime(2020, 3, 31),
            time_constraint_end=datetime.datetime(2020, 5, 31),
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
def test_non_additive_cumulative_metric(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Tests a query with a non-additive cumulative metric to ensure the non-additive constraint is applied."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["every_two_days_bookers"],
            group_by_names=["metric_time"],
            order_by_names=["metric_time"],
            time_constraint_start=datetime.datetime(2019, 12, 31),
            time_constraint_end=datetime.datetime(2020, 1, 3),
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
def test_grain_to_date_cumulative_metric(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Tests a month to date cumulative metric with a constraint to ensure all necessary input data is included."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["revenue_mtd"],
            group_by_names=["metric_time"],
            order_by_names=["metric_time"],
            time_constraint_start=datetime.datetime(2021, 1, 3),
            time_constraint_end=datetime.datetime(2021, 1, 6),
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
def test_cumulative_metric_with_non_adjustable_filter(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Tests a cumulative metric with a filter that cannot be adjusted to ensure all data is included."""
    # Handle ds expression based on engine to support Trino.
    first_ds_expr = f"CAST('2020-03-15' AS {sql_client.sql_plan_renderer.expr_renderer.timestamp_data_type})"
    second_ds_expr = f"CAST('2020-04-30' AS {sql_client.sql_plan_renderer.expr_renderer.timestamp_data_type})"
    where_constraint = f"{{{{ TimeDimension('metric_time', 'day') }}}} = {first_ds_expr} or"
    where_constraint += f" {{{{ TimeDimension('metric_time', 'day') }}}} = {second_ds_expr}"

    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["trailing_2_months_revenue"],
            group_by_names=["metric_time"],
            order_by_names=["metric_time"],
            where_constraints=[where_constraint],
            time_constraint_end=as_datetime("2020-12-31"),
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
def test_cumulative_metric_with_metric_definition_filter(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """Tests a cumulative metric that has a filter defined in the YAML metric definition."""
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["trailing_2_months_revenue_with_filter"],
            group_by_names=["metric_time"],
            order_by_names=["metric_time"],
            time_constraint_start=datetime.datetime(2020, 2, 1),
            time_constraint_end=datetime.datetime(2020, 4, 30),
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


def _filtered_cumulative_engine(
    simple_semantic_manifest: PydanticSemanticManifest, sql_client: SqlClient, filter_location: str, predicate: str
) -> MetricFlowEngine:
    """Build the same cumulative metric via measure migration or a native input reference."""
    manifest = simple_semantic_manifest.copy(deep=True)
    if filter_location == "simple":
        revenue = next(metric for metric in manifest.metrics if metric.name == "revenue")
        revenue.filter = PydanticWhereFilterIntersection(
            where_filters=[PydanticWhereFilter(where_sql_template=predicate)]
        )
        params: dict[str, object] = {"cumulative_type_params": {"metric": {"name": "revenue"}}}
    elif filter_location == "measure":
        params = {"measure": {"name": "txn_revenue", "filter": predicate}}
    else:
        params = {"cumulative_type_params": {"metric": {"name": "revenue", "filter": predicate}}}
    manifest.metrics.append(
        PydanticMetric.parse_obj({"name": "filtered_revenue", "type": "cumulative", "type_params": params})
    )
    ReplaceInputMeasuresWithSimpleMetricsTransformationRule.transform_model(manifest)
    return MetricFlowEngine(semantic_manifest_lookup=SemanticManifestLookup(manifest), sql_client=sql_client)


@pytest.mark.duckdb_only
@pytest.mark.parametrize("filter_location", ["measure", "metric", "simple"])
@pytest.mark.parametrize(
    "predicate, expected",
    [
        ("{{ Dimension('user__home_state_latest') }} = 'CA'", 5000),
        ("{{ TimeDimension('revenue_instance__ds', 'day') }} >= '2020-03-01'", 3000),
    ],
)
def test_cumulative_input_filter(
    simple_semantic_manifest: PydanticSemanticManifest,
    it_helpers: IntegrationTestHelpers,
    filter_location: str,
    predicate: str,
    expected: int,
) -> None:
    """The input predicate selects transactions and the query predicate selects balances."""
    engine = _filtered_cumulative_engine(simple_semantic_manifest, it_helpers.sql_client, filter_location, predicate)
    result = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["filtered_revenue"],
            group_by_names=["metric_time__day"],
            order_by_names=["metric_time__day"],
            where_constraints=["{{ TimeDimension('metric_time', 'day') }} BETWEEN '2020-03-01' AND '2020-03-02'"],
        )
    ).result_df
    assert result is not None
    assert result.rows == ((as_datetime("2020-03-01"), expected), (as_datetime("2020-03-02"), expected))


@pytest.mark.duckdb_only
@pytest.mark.parametrize("filter_location", ["measure", "metric", "simple"])
def test_cumulative_mixed_input_filter_with_bounds(
    simple_semantic_manifest: PydanticSemanticManifest, it_helpers: IntegrationTestHelpers, filter_location: str
) -> None:
    """January and the non-CA March transaction both contribute to the April opening balance."""
    predicate = (
        "{{ TimeDimension('metric_time', 'day') }} < '2020-02-01' OR "
        "{{ Dimension('user__home_state_latest') }} != 'CA'"
    )
    engine = _filtered_cumulative_engine(simple_semantic_manifest, it_helpers.sql_client, filter_location, predicate)
    with pytest.raises(InvalidQueryException, match="cumulative metric"):
        engine.query(MetricFlowQueryRequest.create(metric_names=["filtered_revenue"]))

    result = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["filtered_revenue"],
            group_by_names=["revenue_instance__ds__day"],
            order_by_names=["revenue_instance__ds__day"],
            time_constraint_start=as_datetime("2020-04-01"),
            time_constraint_end=as_datetime("2020-04-02"),
        )
    ).result_df
    assert result is not None
    assert result.rows == ((as_datetime("2020-04-01"), 4000), (as_datetime("2020-04-02"), 4000))


@pytest.mark.parametrize(
    "time_reference",
    ["TimeDimension('metric_time', 'day')", "Dimension('metric_time')", "TimeDimension('revenue_instance__ds', 'day')"],
)
def test_cumulative_time_filter_requires_grouping(query_parser: MetricFlowQueryParser, time_reference: str) -> None:
    """A filter alone cannot choose which running balance to return."""
    with pytest.raises(InvalidQueryException, match="cumulative metric"):
        query_parser.parse_and_validate_query(
            metric_names=("revenue_all_time",), where_constraint_strs=("{{ " + time_reference + " }} >= '2020-01-01'",)
        )


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    "time_name, alias",
    [("metric_time", None), ("revenue_instance__ds", None), ("revenue_instance__ds", "closing_month")],
)
def test_cumulative_time_filter_grouped_by_month(
    it_helpers: IntegrationTestHelpers, time_name: str, alias: str | None
) -> None:
    """A monthly closing balance includes revenue earned before the filtered days."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["revenue_all_time"],
            group_by=[TimeDimensionParameter(name=time_name, grain="month", alias=alias)],
            where_constraints=["{{ TimeDimension('" + time_name + "', 'day') }} BETWEEN '2020-04-01' AND '2020-04-30'"],
        )
    ).result_df
    assert result is not None
    # April opens at 8,000 and a transaction on April 2 increases the closing balance.
    assert tuple(result.column_names) == (alias or f"{time_name}__month", "revenue_all_time")
    assert result.rows == ((as_datetime("2020-04-01"), 12000),)


def test_cumulative_filter_scope(query_parser: MetricFlowQueryParser) -> None:
    """Other entities' dates and filters on sibling metrics do not expand this metric over time."""
    query_parser.parse_and_validate_query(
        metric_names=("revenue_all_time",), where_constraint_strs=("{{ Dimension('user__ds') }} >= '2020-01-01'",)
    )
    query_parser.parse_and_validate_query(
        metric_names=("revenue_all_time", "bookings_join_to_time_spine_with_tiered_filters")
    )


@pytest.mark.parametrize("filter_location", ["input", "cumulative", "derived_input", "derived"])
def test_nested_cumulative_time_filter(
    simple_semantic_manifest: PydanticSemanticManifest, filter_location: str
) -> None:
    """Time filters anywhere along the path to the simple input require a time group."""
    manifest = simple_semantic_manifest.copy(deep=True)
    simple_input: dict[str, object] = {"name": "revenue"}
    cumulative_input: dict[str, object] = {"name": "filtered_revenue"}
    cumulative: dict[str, object] = {
        "name": "filtered_revenue",
        "type": "cumulative",
        "type_params": {"cumulative_type_params": {"metric": simple_input}},
    }
    derived: dict[str, object] = {
        "name": "derived_revenue",
        "type": "derived",
        "type_params": {"expr": "filtered_revenue", "metrics": [cumulative_input]},
    }
    locations = {"input": simple_input, "cumulative": cumulative, "derived_input": cumulative_input, "derived": derived}
    locations[filter_location]["filter"] = "{{ Dimension('metric_time') }} >= '2020-01-01'"
    manifest.metrics.extend((PydanticMetric.parse_obj(cumulative), PydanticMetric.parse_obj(derived)))
    parser = MetricFlowQueryParser(semantic_manifest_lookup=SemanticManifestLookup(manifest))
    with pytest.raises(InvalidQueryException, match="cumulative metric 'filtered_revenue'"):
        parser.parse_and_validate_query(metric_names=("derived_revenue",))


def test_cumulative_explicit_bounds_without_group(it_helpers: IntegrationTestHelpers) -> None:
    """Without a time group, only transactions in the requested range contribute to the total."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=("revenue_all_time",),
            time_constraint_start=as_datetime("2020-02-01"),
            time_constraint_end=as_datetime("2020-02-29"),
        )
    ).result_df
    assert result is not None
    assert result.rows == ((4000,),)


@pytest.mark.duckdb_only
@pytest.mark.parametrize("level", SqlOptimizationLevel)
def test_period_aggregation_metric_named_like_entity(
    simple_semantic_manifest: PydanticSemanticManifest,
    it_helpers: IntegrationTestHelpers,
    level: SqlOptimizationLevel,
) -> None:
    """Preserve the numeric alias throughout window reaggregation and grouping."""
    manifest = simple_semantic_manifest.copy(deep=True)
    original = next(metric for metric in manifest.metrics if metric.name == "revenue_all_time")
    manifest.metrics.append(original.copy(deep=True, update={"name": "user"}))
    engine = MetricFlowEngine(SemanticManifestLookup(manifest), it_helpers.sql_client)
    results = []
    for name in (original.name, "user"):
        result = engine.query(
            MetricFlowQueryRequest.create(
                metrics=(MetricParameter(name=name, alias="amount"),),
                group_by_names=("metric_time__month", "user"),
                time_constraint_start=datetime.datetime(2020, 1, 1),
                time_constraint_end=datetime.datetime(2020, 3, 31),
                sql_optimization_level=level,
            )
        ).result_df
        assert result is not None and any(row[-1] is not None for row in result.rows)
        results.append(Counter(result.rows))
    assert results[0] == results[1]
