from __future__ import annotations

import datetime
import logging
from typing import Optional

import pytest
from _pytest.fixtures import FixtureRequest
from metricflow_semantics.test_helpers.config_helpers import MetricFlowTestConfiguration

from metricflow.engine.metricflow_engine import MetricFlowQueryRequest
from metricflow.protocols.sql_client import SqlClient
from metricflow.sql.optimizer.optimization_levels import SqlOptimizationLevel
from metricflow_semantic_interfaces.test_utils import as_datetime
from tests_metricflow.integration.conftest import IntegrationTestHelpers
from tests_metricflow.snapshot_utils import assert_str_snapshot_equal

logger = logging.getLogger(__name__)

_DAY = "{{ TimeDimension('metric_time', 'day') }}"
_VISIT_DAY = "{{ TimeDimension('visit__ds', 'day') }}"
_WEEK = "{{ TimeDimension('metric_time', 'week') }}"
_REFERRER = "{{ Dimension('visit__referrer_id') }}"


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


def _query_rows(
    it_helpers: IntegrationTestHelpers,
    metric_name: str,
    group_by_names: tuple[str, ...] = (),
    where_constraints: tuple[str, ...] = (),
    time_range: Optional[tuple[str, str]] = None,
    sql_optimization_level: SqlOptimizationLevel = SqlOptimizationLevel.default_level(),
) -> tuple[tuple[object, ...], ...]:
    result = it_helpers.mf_engine.query(
        MetricFlowQueryRequest.create(
            metric_names=(metric_name,),
            group_by_names=group_by_names,
            order_by_names=group_by_names,
            where_constraints=where_constraints,
            time_constraint_start=as_datetime(time_range[0]) if time_range else None,
            time_constraint_end=as_datetime(time_range[1]) if time_range else None,
            sql_optimization_level=sql_optimization_level,
        )
    ).result_df
    assert result is not None
    return tuple(result.rows)


def _days(start: str, end: str) -> frozenset[datetime.datetime]:
    day_count = (as_datetime(end) - as_datetime(start)).days + 1
    return frozenset(as_datetime(start) + datetime.timedelta(days=offset) for offset in range(day_count))


@pytest.mark.duckdb_only
@pytest.mark.parametrize("sql_optimization_level", [SqlOptimizationLevel.O0, SqlOptimizationLevel.default_level()])
@pytest.mark.parametrize(
    "where_constraints, time_range",
    [
        pytest.param((), ("2020-01-01", "2020-01-06"), id="range"),
        pytest.param((f"{_DAY} <= '2020-01-06'",), None, id="date_filter"),
        pytest.param((f"{_VISIT_DAY} <= '2020-01-06'",), None, id="named_date_filter"),
        pytest.param((f"{_WEEK} = '2019-12-30' OR {_DAY} = '2020-01-06'",), None, id="hidden_week_filter"),
        pytest.param((f"{_DAY} <= '2020-01-06'",), ("2020-01-01", "2020-01-31"), id="range_and_date_filter"),
    ],
)
@pytest.mark.parametrize(
    "metric_name, value_without_conversions", [("visit_buy_conversions", 0), ("visit_buy_conversion_rate", None)]
)
def test_date_range_does_not_move_conversions(
    it_helpers: IntegrationTestHelpers,
    metric_name: str,
    value_without_conversions: Optional[int],
    where_constraints: tuple[str, ...],
    time_range: Optional[tuple[str, str]],
    sql_optimization_level: SqlOptimizationLevel,
) -> None:
    """A purchase on January 7 belongs to that day's visit, even if the selected dates end on January 6.

    The user also visited on January 6. `visit_buy_conversions` has a window, and `visit_buy_conversion_rate` doesn't.
    """
    group_by_names = ("metric_time__day",)
    all_rows = _query_rows(it_helpers, metric_name, group_by_names)
    selected_rows = _query_rows(
        it_helpers, metric_name, group_by_names, where_constraints, time_range, sql_optimization_level
    )
    assert selected_rows == tuple(row for row in all_rows if row[0] in _days("2020-01-01", "2020-01-06"))
    # Without this, the comparison could pass because no visit was available for the January 7 purchase to move to.
    assert selected_rows[-1] == (as_datetime("2020-01-06"), value_without_conversions)


@pytest.mark.duckdb_only
@pytest.mark.parametrize("group_by_names", [(), ("metric_time__month",)])
def test_date_filters_split_conversions_once(
    it_helpers: IntegrationTestHelpers, group_by_names: tuple[str, ...]
) -> None:
    """Back-to-back periods add up to the total, with no purchase counted in both."""
    metric_name = "visit_buy_conversions"
    first, second, total = (
        _query_rows(it_helpers, metric_name, group_by_names, where_constraints)[0][-1]
        for where_constraints in ((f"{_DAY} <= '2020-01-06'",), (f"{_DAY} > '2020-01-06'",), ())
    )
    assert (first, second, total) == (6, 2, 8)


@pytest.mark.duckdb_only
def test_date_ranges_split_conversions_once(it_helpers: IntegrationTestHelpers) -> None:
    """Same as above, but with a time range and no group."""
    metric_name = "visit_buy_conversions"
    assert _query_rows(it_helpers, metric_name, time_range=("2020-01-01", "2020-01-06")) == ((6,),)
    assert _query_rows(it_helpers, metric_name, time_range=("2020-01-07", "2020-01-31")) == ((2,),)


@pytest.mark.duckdb_only
def test_column_filter_selects_visits_before_conversions_are_matched(it_helpers: IntegrationTestHelpers) -> None:
    """Unlike a date filter, a filter on another column still moves a purchase to an earlier visit that passes it."""
    group_by_names = ("metric_time__day",)
    rows = _query_rows(
        it_helpers,
        "visit_buy_conversions",
        group_by_names,
        (f"{_REFERRER} = 'homepage_1'",),
        ("2020-01-06", "2020-01-31"),
    )
    assert rows == ((as_datetime("2020-01-06"), 1),)


@pytest.mark.duckdb_only
def test_date_range_with_one_visit_per_conversion(it_helpers: IntegrationTestHelpers) -> None:
    """The user with a purchase on January 10 has no other visit, so the range has never affected the match."""
    rows = _query_rows(
        it_helpers, "visit_buy_conversion_rate", ("metric_time__day",), time_range=("2020-01-10", "2020-01-10")
    )
    assert rows == ((as_datetime("2020-01-10"), 1.0),)


@pytest.mark.duckdb_only
def test_filled_metric_stays_within_date_range(it_helpers: IntegrationTestHelpers) -> None:
    """Events after the range are only read to match conversions, so they don't add days to the output."""
    rows = _query_rows(
        it_helpers,
        "visit_buy_conversion_rate_7days_fill_nulls_with_0",
        ("metric_time__day",),
        time_range=("2020-01-03", "2020-01-06"),
    )
    assert frozenset(row[0] for row in rows).issubset(_days("2020-01-03", "2020-01-06"))
    assert rows[-1] == (as_datetime("2020-01-06"), 0)
