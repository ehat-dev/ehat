from __future__ import annotations

import datetime
import logging
from collections import Counter
from copy import deepcopy
from decimal import Decimal
from typing import Union, cast

import pytest
from _pytest.fixtures import FixtureRequest
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from metricflow_semantics.specs.query_param_implementations import (
    DimensionOrEntityParameter,
    MetricParameter,
    OrderByParameter,
)
from metricflow_semantics.test_helpers.config_helpers import MetricFlowTestConfiguration

from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
from metricflow.protocols.sql_client import SqlClient
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow_semantic_interfaces.implementations.metric import (
    PydanticMetric,
    PydanticMetricInput,
    PydanticMetricTimeWindow,
    PydanticMetricTypeParams,
)
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from metricflow_semantic_interfaces.type_enums import MetricType
from metricflow_semantic_interfaces.validations.semantic_manifest_validator import SemanticManifestValidator
from tests_metricflow.fixtures.manifest_fixtures import MetricFlowEngineTestFixture
from tests_metricflow.integration.conftest import IntegrationTestHelpers
from tests_metricflow.snapshot_utils import assert_str_snapshot_equal
from tests_metricflow.sql.compare_data_table import check_data_tables_are_equal

logger = logging.getLogger(__name__)


@pytest.mark.duckdb_only
def test_ratio_input_aliases(
    simple_semantic_manifest: PydanticSemanticManifest, it_helpers: IntegrationTestHelpers
) -> None:
    """Unicode letters and non-leading dollar signs are valid in unquoted DuckDB aliases."""
    manifest = deepcopy(simple_semantic_manifest)
    ratio = next(metric for metric in manifest.metrics if metric.name == "instant_booking_value_ratio")
    numerator, denominator = ratio.input_metrics
    numerator.alias = "réservations$instant"
    denominator.alias = "合計$"
    SemanticManifestValidator().checked_validations(manifest)

    engine = MetricFlowEngine(
        semantic_manifest_lookup=SemanticManifestLookup(manifest), sql_client=it_helpers.sql_client
    )
    result = engine.query(MetricFlowQueryRequest.create(metric_names=[ratio.name]))
    if result.result_df is None:
        pytest.fail("Expected a ratio result")
    expected = it_helpers.sql_client.query(
        "SELECT SUM(booking_value) FILTER (WHERE is_instant) / SUM(booking_value) "
        f"AS {ratio.name} FROM {it_helpers.source_schema}.fct_bookings"
    )
    check_data_tables_are_equal(expected, result.result_df)


@pytest.mark.sql_engine_snapshot
def test_metric_name_same_as_dimension_name(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    name_edge_case_it_helpers: IntegrationTestHelpers,
) -> None:
    """Check a soon-to-be-deprecated use case where a manifest contains a metric with the same name as a dimension."""
    query_result = name_edge_case_it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["homonymous_metric_and_dimension"],
            group_by_names=["booking__homonymous_metric_and_dimension"],
            order_by_names=["booking__homonymous_metric_and_dimension"],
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
def test_homonymous_metric_and_entity(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    name_edge_case_it_helpers: IntegrationTestHelpers,
) -> None:
    """Check a soon-to-be-deprecated use case where a manifest contains a metric with the same name as an entity."""
    query_result = name_edge_case_it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["homonymous_metric_and_entity"],
            group_by_names=["metric_time"],
            order_by_names=["metric_time", "homonymous_metric_and_entity"],
            where_constraints=["homonymous_metric_and_entity IS NOT NULL"],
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
def test_filter_by_metric_name_with_2_measures_from_same_source_node(
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    name_edge_case_it_helpers: IntegrationTestHelpers,
) -> None:
    """Check a soon-to-be-deprecated use case of filtering by a metric name with 2 metrics from the same source node."""
    query_result = name_edge_case_it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["homonymous_metric_and_entity", "homonymous_metric_and_dimension"],
            group_by_names=["metric_time"],
            order_by_names=["metric_time", "homonymous_metric_and_entity"],
            where_constraints=["homonymous_metric_and_entity IS NOT NULL"],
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


@pytest.mark.parametrize("metric_name", ["homonymous_metric_and_entity", "homonymous_metric_and_dimension"])
def test_filter_by_entity_with_simple_metric(
    name_edge_case_it_helpers: IntegrationTestHelpers, metric_name: str
) -> None:
    """The entity filter must read the entity, even when the numeric metric has the same name."""
    engine = name_edge_case_it_helpers.mf_engine
    expected = engine.query(
        MetricFlowQueryRequest.create(metric_names=[metric_name], group_by_names=["metric_time"])
    ).result_df
    # The fixture assigns this entity value to every booking.
    actual = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=[metric_name],
            group_by_names=["metric_time"],
            where_constraints=["{{ Entity('homonymous_metric_and_entity') }} = 'dummy_entity_value'"],
        )
    ).result_df
    assert expected is not None and actual is not None
    check_data_tables_are_equal(expected_table=expected, actual_table=actual)

    excluded = engine.query(
        MetricFlowQueryRequest.create(
            metric_names=[metric_name],
            group_by_names=["metric_time"],
            where_constraints=["{{ Entity('homonymous_metric_and_entity') }} <> 'dummy_entity_value'"],
        )
    ).result_df
    assert excluded is not None and excluded.row_count == 0


def test_qualified_dimension_and_metric_filter(name_edge_case_it_helpers: IntegrationTestHelpers) -> None:
    """A qualified dimension stays distinct from a same-named metric even in a selective filter."""
    result = name_edge_case_it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["homonymous_metric_and_dimension"],
            group_by_names=["metric_time"],
            where_constraints=[
                "{{ Dimension('booking__homonymous_metric_and_dimension') }} <> 'dummy_dimension_value'"
            ],
        )
    ).result_df
    assert result is not None and result.row_count == 0


def test_group_by_homonymous_entity_with_dimension_filter(name_edge_case_it_helpers: IntegrationTestHelpers) -> None:
    """An unrelated dimension filter must preserve both the grouping key and the metric input."""
    engine = name_edge_case_it_helpers.mf_engine
    expected = engine.query(MetricFlowQueryRequest.create(metric_names=["homonymous_metric_and_entity"])).result_df
    result = engine.query(
        MetricFlowQueryRequest.create(
            metrics=[MetricParameter(name="homonymous_metric_and_entity", alias="total")],
            group_by_names=["homonymous_metric_and_entity"],
            limit=1,
            where_constraints=["{{ Dimension('booking__homonymous_metric_and_dimension') }} = 'dummy_dimension_value'"],
        )
    ).result_df
    assert expected is not None and result is not None and result.row_count == 1
    assert result.rows[0][0] == "dummy_entity_value"
    assert result.rows[0][1] == pytest.approx(expected.rows[0][0])


@pytest.mark.parametrize("metric_name", ["doubled_booking_value", "relative_booking_value"])
def test_compute_from_metric_named_after_grouping_key(
    name_edge_case_it_helpers: IntegrationTestHelpers, metric_name: str
) -> None:
    """A metric expression and its grouping key must read different columns, including across a shared CTE."""
    result = name_edge_case_it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metrics=[
                MetricParameter(name=metric_name),
                MetricParameter(name="homonymous_metric_and_entity", alias="total"),
            ],
            group_by_names=["homonymous_metric_and_entity"],
        )
    ).result_df
    assert result is not None and result.row_count == 1
    row = result.rows[0]
    assert row[0] == "dummy_entity_value"
    total = cast(Union[float, Decimal], row[result.column_name_index("total")])
    expected = 2 * total if metric_name == "doubled_booking_value" else 1
    assert row[result.column_name_index(metric_name)] == pytest.approx(expected)


@pytest.mark.parametrize("metric_name", ["doubled_booking_value", "relative_booking_value"])
def test_computed_metric_named_after_grouping_key(
    name_edge_case_manifest: SemanticManifestLookup,
    name_edge_case_it_helpers: IntegrationTestHelpers,
    metric_name: str,
) -> None:
    """A computed metric must keep its numeric value until the final alias projection."""
    manifest = cast(PydanticSemanticManifest, name_edge_case_manifest.semantic_manifest).copy(deep=True)
    entity = next(
        item
        for model in manifest.semantic_models
        for item in model.entities
        if item.name == "homonymous_metric_and_entity"
    )
    entity.name = metric_name
    engine = MetricFlowEngineTestFixture.from_parameters(
        name_edge_case_it_helpers.sql_client, manifest
    ).metricflow_engine
    metric = MetricParameter(name=metric_name, alias="total")
    expected = engine.query(MetricFlowQueryRequest.create(metrics=[metric])).result_df
    result = engine.query(
        MetricFlowQueryRequest.create(
            metrics=[metric],
            group_by_names=[metric_name],
            where_constraints=[f"{{{{ Entity('{metric_name}') }}}} = 'dummy_entity_value'"],
        )
    ).result_df
    assert expected is not None and result is not None and result.row_count == 1
    assert result.rows[0][0] == "dummy_entity_value"
    assert result.rows[0][1] == pytest.approx(expected.rows[0][0])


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
        if result is None or not any(row[-1] is not None for row in result.rows):
            pytest.fail(f"Expected cumulative amounts for {name}")
        results.append(Counter(result.rows))
    if results[0] != results[1]:
        pytest.fail("Renaming the cumulative metric changed the monthly amounts per user")


@pytest.mark.duckdb_only
@pytest.mark.parametrize("level", SqlOptimizationLevel)
def test_offset_conversion_alias_matches_entity(
    simple_semantic_manifest: PydanticSemanticManifest,
    it_helpers: IntegrationTestHelpers,
    level: SqlOptimizationLevel,
) -> None:
    """The shifted expression must use the conversion rate even when its input alias names the session key."""
    manifest = simple_semantic_manifest.copy(deep=True)
    rate = "visit_buy_conversion_rate_7days"
    for name, alias in (("prior_day_conversion_rate", None), ("prior_rate_by_session", "session")):
        manifest.metrics.append(
            PydanticMetric(
                name=name,
                type=MetricType.DERIVED,
                type_params=PydanticMetricTypeParams(
                    expr=alias or rate,
                    metrics=[
                        PydanticMetricInput(
                            name=rate, alias=alias, offset_window=PydanticMetricTimeWindow(count=1, granularity="day")
                        )
                    ],
                ),
            )
        )
    engine = MetricFlowEngine(SemanticManifestLookup(manifest), it_helpers.sql_client)
    groups = ("metric_time__day", "session")
    results = []
    for metric in ("prior_day_conversion_rate", "prior_rate_by_session"):
        result = engine.query(
            MetricFlowQueryRequest.create(
                metric_names=(metric,), group_by_names=groups, order_by_names=groups, sql_optimization_level=level
            )
        ).result_df
        if result is None or not any(row[-1] is not None for row in result.rows):
            pytest.fail(f"Expected conversion rates for {metric}")
        results.append(result.rows)
    if results[0] != results[1]:
        pytest.fail("Changing the input alias changed the conversion rates per session")


@pytest.mark.duckdb_only
@pytest.mark.parametrize("level", [SqlOptimizationLevel.O0, SqlOptimizationLevel.O5])
@pytest.mark.parametrize("metric_first", [False, True])
def test_derived_metric_and_input_alias_named_like_entity(
    simple_semantic_manifest: PydanticSemanticManifest,
    it_helpers: IntegrationTestHelpers,
    level: SqlOptimizationLevel,
    metric_first: bool,
) -> None:
    """Keep the listing key distinct when both the raw expression input and its result are named listing."""
    manifest = simple_semantic_manifest.copy(deep=True)
    manifest.metrics.append(
        PydanticMetric(
            name="listing",
            type=MetricType.DERIVED,
            type_params=PydanticMetricTypeParams(
                expr="listing * 2", metrics=[PydanticMetricInput(name="bookings", alias="listing")]
            ),
        )
    )
    engine = MetricFlowEngine(SemanticManifestLookup(manifest), it_helpers.sql_client)
    metric = MetricParameter("listing", alias="total" if metric_first else None)
    entity = DimensionOrEntityParameter("listing", alias=None if metric_first else "listing_key")
    order = (OrderByParameter(metric, descending=True), OrderByParameter(entity))
    result = engine.query(
        MetricFlowQueryRequest.create(
            metrics=(metric,),
            group_by=(entity,),
            order_by=order if metric_first else order[::-1],
            sql_optimization_level=level,
        )
    ).result_df
    expected = it_helpers.sql_client.query(
        f"SELECT listing_id AS {entity.alias or entity.name}, 2 * COUNT(*) AS {metric.alias or metric.name} "
        f"FROM {it_helpers.source_schema}.fct_bookings GROUP BY 1 ORDER BY {'2 DESC, 1' if metric_first else '1, 2 DESC'}"
    )
    if result is None or result.column_descriptions != expected.column_descriptions:
        pytest.fail(f"Expected {expected.column_descriptions}, got {result and result.column_descriptions}")
    check_data_tables_are_equal(expected_table=expected, actual_table=result, ignore_order=False)
