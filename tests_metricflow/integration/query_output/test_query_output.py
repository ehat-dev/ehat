from __future__ import annotations

import pytest
from _pytest.fixtures import FixtureRequest
from metricflow_semantics.errors.error_classes import InvalidQueryException
from metricflow_semantics.specs.query_param_implementations import (
    DimensionOrEntityParameter,
    MetricParameter,
    OrderByParameter,
    TimeDimensionParameter,
)
from metricflow_semantics.test_helpers.config_helpers import MetricFlowTestConfiguration

from metricflow.engine.metricflow_engine import MetricFlowQueryRequest
from metricflow.protocols.sql_client import SqlClient
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from tests_metricflow.fixtures.manifest_fixtures import MetricFlowEngineTestFixture
from tests_metricflow.integration.conftest import IntegrationTestHelpers
from tests_metricflow.snapshot_utils import assert_str_snapshot_equal
from tests_metricflow.sql.compare_data_table import assert_data_tables_equal, check_data_tables_are_equal


@pytest.mark.sql_engine_snapshot
@pytest.mark.duckdb_only
def test_aliases_with_metrics(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    metric_param = MetricParameter(name="bookings", alias="bookings_alias")
    time_dimension_param = TimeDimensionParameter(name="metric_time__day", alias="booking_day")
    dimension_param = DimensionOrEntityParameter(name="listing__capacity_latest", alias="listing_capacity")
    entity_param = DimensionOrEntityParameter(name="listing", alias="listing_id")
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metrics=(metric_param,),
            group_by=(time_dimension_param, dimension_param, entity_param),
            order_by=(
                OrderByParameter(time_dimension_param),
                OrderByParameter(dimension_param),
                OrderByParameter(entity_param),
                OrderByParameter(metric_param),
            ),
            where_constraints=("{{ Metric('bookings', ['listing']) }} > 2",),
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


@pytest.mark.parametrize("with_order_by", (False, True))
@pytest.mark.parametrize("grouped", (False, True))
def test_limit_zero_returns_no_rows(
    with_order_by: bool,
    grouped: bool,
    it_helpers: IntegrationTestHelpers,
) -> None:
    """A supplied zero limit returns no rows regardless of ordering."""
    metric = MetricParameter(name="bookings")
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metrics=(metric,),
            group_by=(TimeDimensionParameter(name="metric_time__day"),) if grouped else (),
            order_by=(OrderByParameter(metric),) if with_order_by else (),
            limit=0,
        )
    )

    assert query_result.result_df is not None
    assert query_result.result_df.row_count == 0


def test_zero_limit_overrides_saved_query_limit(it_helpers: IntegrationTestHelpers) -> None:
    """A caller can request an empty result even if the saved query sets a positive limit."""
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(saved_query_name="p0_booking_with_order_by_and_limit", limit=0)
    ).result_df
    assert result is not None and result.row_count == 0


@pytest.mark.parametrize("level", SqlOptimizationLevel)
@pytest.mark.parametrize("day_alias, metric_alias", [(None, None), ("booked_on", None), ("bookings", "total")])
def test_result_order_survives_output_projection(
    it_helpers: IntegrationTestHelpers, level: SqlOptimizationLevel, day_alias: str | None, metric_alias: str | None
) -> None:
    """Return the top five days in order, even when the day's alias shadows the original metric name."""
    day = TimeDimensionParameter(name="metric_time__day", alias=day_alias)
    bookings = MetricParameter(name="bookings", alias=metric_alias)
    request = MetricFlowQueryRequest.create(
        metrics=(bookings,),
        group_by=(day,),
        order_by=(OrderByParameter(bookings, descending=True), OrderByParameter(day)),
        limit=5,
        sql_optimization_level=level,
    )
    explanation = it_helpers.mf_engine.explain(request)
    root = explanation.convert_to_execution_plan_result.convert_to_sql_plan_result.sql_plan.render_node.as_select_node
    assert root and root.limit == 5
    assert tuple(order.desc for order in root.order_bys) == (True, False)
    assert tuple(column.column_alias for column in root.select_columns) == (
        day_alias or day.name,
        metric_alias or bookings.name,
    )
    result = it_helpers.mf_engine.query(request).result_df
    assert result is not None and result.row_count == 5
    expected = it_helpers.sql_client.query(
        f"SELECT ds, COUNT(*) FROM {it_helpers.source_schema}.fct_bookings GROUP BY ds ORDER BY COUNT(*) DESC, ds LIMIT 5"
    )
    assert result.rows == expected.rows


@pytest.mark.duckdb_only
@pytest.mark.parametrize("level", (SqlOptimizationLevel.O1, SqlOptimizationLevel.O5))
def test_top_three_with_crossed_output_aliases(it_helpers: IntegrationTestHelpers, level: SqlOptimizationLevel) -> None:
    """Both sort keys have their source names reused, and ties must be broken by day."""
    bookings = MetricParameter(name="bookings", alias="total")
    day = TimeDimensionParameter(name="metric_time__day", alias="BOOKINGS")
    instant = DimensionOrEntityParameter(name="booking__is_instant", alias="Metric_Time__Day")
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metrics=(bookings,),
            group_by=(day, instant),
            where_constraints=("{{ Dimension('booking__is_instant') }}",),
            order_by=(OrderByParameter(bookings, descending=True), OrderByParameter(day, descending=True)),
            limit=3,
            sql_optimization_level=level,
        )
    ).result_df
    expected = it_helpers.sql_client.query(
        f"""SELECT ds AS BOOKINGS, is_instant AS Metric_Time__Day, COUNT(*) AS total
            FROM {it_helpers.source_schema}.fct_bookings
            WHERE is_instant GROUP BY ds, is_instant ORDER BY COUNT(*) DESC, ds DESC LIMIT 3"""
    )
    if result is None or result.column_descriptions != expected.column_descriptions:
        pytest.fail(f"Expected columns {expected.column_descriptions}, got {result}")
    check_data_tables_are_equal(expected_table=expected, actual_table=result, ignore_order=False)


@pytest.mark.sql_engine_snapshot
@pytest.mark.duckdb_only
def test_aliases_without_metrics(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    time_dimension_param = TimeDimensionParameter(name="metric_time__day", alias="booking_day")
    dimension_param = DimensionOrEntityParameter(name="listing__capacity_latest", alias="listing_capacity")
    entity_param = DimensionOrEntityParameter(name="listing", alias="listing_id")
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            group_by=(time_dimension_param, dimension_param, entity_param),
            order_by=(
                OrderByParameter(time_dimension_param),
                OrderByParameter(dimension_param),
                OrderByParameter(entity_param),
            ),
            where_constraints=("{{ Dimension('listing__capacity_latest') }} > 2",),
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
@pytest.mark.duckdb_only
def test_multiple_metrics_with_alias(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metrics=(
                MetricParameter(name="bookings", alias="bookings_alias"),
                MetricParameter(name="booking_fees", alias="bookings_fees_alias"),
            ),
            group_by_names=["metric_time__day"],
            order_by_names=["metric_time__day"],
            where_constraints=("{{ Metric('bookings', ['listing']) }} > 2",),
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
@pytest.mark.duckdb_only
def test_derived_metric_alias(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metrics=(MetricParameter(name="booking_fees", alias="booking_fees_alias"),),
            group_by_names=["metric_time__day"],
            order_by_names=["metric_time__day"],
            where_constraints=("{{ Metric('bookings', ['listing']) }} > 2",),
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
@pytest.mark.duckdb_only
def test_scd_with_coarser_grain(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    scd_it_helpers: IntegrationTestHelpers,
) -> None:
    query_result = scd_it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metrics=(MetricParameter(name="family_bookings"),),
            group_by_names=["listing__capacity", "metric_time__month"],
            order_by_names=["listing__capacity", "metric_time__month"],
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
@pytest.mark.duckdb_only
def test_scd_group_by_without_metric_time(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    scd_it_helpers: IntegrationTestHelpers,
) -> None:
    query_result = scd_it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metrics=(MetricParameter(name="family_bookings"),),
            group_by_names=["listing__capacity"],
            order_by_names=["listing__capacity"],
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
@pytest.mark.duckdb_only
def test_scd_filter_without_metric_time(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    scd_it_helpers: IntegrationTestHelpers,
) -> None:
    query_result = scd_it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metrics=(MetricParameter(name="family_bookings"),),
            where_constraints=("{{ Dimension('listing__capacity') }} > 2",),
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
@pytest.mark.duckdb_only
def test_multiple_time_spines(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["subdaily_join_to_time_spine_metric", "subdaily_cumulative_window_metric"],
            group_by_names=["metric_time__alien_day", "metric_time__hour"],
            order_by_names=["metric_time__alien_day", "metric_time__hour"],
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
@pytest.mark.duckdb_only
def test_saved_query_with_order_by_and_limit(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(saved_query_name="p0_booking_with_order_by_and_limit")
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
@pytest.mark.duckdb_only
def test_saved_query_override_order_by_and_limit(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            saved_query_name="p0_booking_with_order_by_and_limit",
            order_by_names=["bookings", "views", "listing__capacity_latest", "metric_time__day"],
            limit=5,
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
def test_saved_query_min_max_only(
    it_helpers: IntegrationTestHelpers, simple_semantic_manifest: PydanticSemanticManifest
) -> None:
    """A saved query returns the same single row of bounds as the inline query."""
    manifest = simple_semantic_manifest.copy(deep=True)
    saved_query = next(query for query in manifest.saved_queries if query.name == "dimensions_only")
    group_by_name = "Dimension('listing__capacity_latest')"
    saved_query.query_params.group_by = [group_by_name]
    engine = MetricFlowEngineTestFixture.from_parameters(it_helpers.sql_client, manifest).metricflow_engine

    saved = engine.query(MetricFlowQueryRequest.create(saved_query_name=saved_query.name, min_max_only=True)).result_df
    inline = engine.query(MetricFlowQueryRequest.create(group_by_names=[group_by_name], min_max_only=True)).result_df
    if saved is None or inline is None:
        pytest.fail("Expected the smallest and largest capacity.")
    assert_data_tables_equal(saved, inline)
    if saved.row_count != 1 or saved.column_count != 2:
        pytest.fail(f"Expected one row with a minimum and a maximum, got {saved.text_format()}")


@pytest.mark.duckdb_only
def test_saved_query_with_metrics_rejects_min_max_only(it_helpers: IntegrationTestHelpers) -> None:
    """The option is rejected for metrics, as it is in an inline query, instead of being ignored."""
    with pytest.raises(InvalidQueryException, match="min_max_only"):
        it_helpers.mf_engine.query(MetricFlowQueryRequest.create(saved_query_name="p0_booking", min_max_only=True))


@pytest.mark.sql_engine_snapshot
@pytest.mark.duckdb_only
def test_semi_additive_measure_with_where_filter(  # noqa: D103
    request: FixtureRequest,
    mf_test_configuration: MetricFlowTestConfiguration,
    sql_client: SqlClient,
    it_helpers: IntegrationTestHelpers,
) -> None:
    query_result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=["current_account_balance_by_user"],
            group_by_names=["user"],
            order_by_names=["user"],
            where_constraints=("{{ Dimension('account__account_type') }} = 'savings'",),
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
