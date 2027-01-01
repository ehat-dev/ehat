from __future__ import annotations

import datetime
import logging
from typing import Optional

import pytest
from ehat_semantics.errors.error_classes import InvalidQueryException
from ehat_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from ehat_semantics.specs.query_param_implementations import TimeDimensionParameter

from ehat.engine.ehat_engine import EhatEngine, EhatQueryRequest
from ehat_semantic_interfaces.implementations.filters.where_filter import (
    PydanticWhereFilter,
    PydanticWhereFilterIntersection,
)
from ehat_semantic_interfaces.implementations.metric import PydanticMetric
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from ehat_semantic_interfaces.protocols import SemanticManifest
from tests_ehat.integration.conftest import IntegrationTestHelpers

logger = logging.getLogger(__name__)

_DAY = "{{ TimeDimension('metric_time', 'day') }}"
_NAMED_DAY = "{{ TimeDimension('revenue_instance__ds', 'day') }}"
_MONTH = "{{ TimeDimension('metric_time', 'month') }}"
_USER = "{{ Entity('user') }}"


def _query_rows(
    engine: EhatEngine,
    metric_names: tuple[str, ...],
    group_by_names: tuple[str, ...] = (),
    where_constraints: tuple[str, ...] = (),
    bounds: Optional[tuple[str, str]] = None,
) -> tuple[tuple[object, ...], ...]:
    result = engine.query(
        EhatQueryRequest.create(
            metric_names=metric_names,
            group_by_names=group_by_names,
            order_by_names=group_by_names,
            where_constraints=where_constraints,
            time_constraint_start=datetime.datetime.fromisoformat(bounds[0]) if bounds else None,
            time_constraint_end=datetime.datetime.fromisoformat(bounds[1]) if bounds else None,
        )
    ).result_df
    assert result is not None
    return tuple(tuple(row) for row in result.rows)


def _engine_with_metrics(
    it_helpers: IntegrationTestHelpers, semantic_manifest: SemanticManifest, *metrics: dict[str, object]
) -> EhatEngine:
    manifest = PydanticSemanticManifest.parse_obj(semantic_manifest).copy(deep=True)
    manifest.metrics.extend(PydanticMetric.parse_obj(metric) for metric in metrics)
    return EhatEngine(semantic_manifest_lookup=SemanticManifestLookup(manifest), sql_client=it_helpers.sql_client)


def _cumulative_metric(name: str, input_metric: dict[str, object]) -> dict[str, object]:
    return {
        "name": name,
        "type": "cumulative",
        "type_params": {"cumulative_type_params": {"metric": input_metric}},
    }


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    "where_constraints, bounds, expected",
    [
        # The revenue is 1000 on January 1, 4000 on February 1, 3000 on March 1, and 4000 on April 2.
        pytest.param((f"{_DAY} BETWEEN '2020-03-31' AND '2020-04-02'",), None, 12000, id="range"),
        pytest.param((f"{_DAY} = '2020-04-02'",), None, 12000, id="one_day"),
        pytest.param((f"{_NAMED_DAY} BETWEEN '2020-03-31' AND '2020-04-02'",), None, 12000, id="named_date"),
        pytest.param((), ("2020-03-31", "2020-04-02"), 12000, id="bounds"),
        pytest.param((), ("2020-04-02", "2020-04-02"), 12000, id="one_day_bounds"),
        pytest.param((), ("2020-03-05", "2020-03-31"), 8000, id="bounds_without_revenue"),
        pytest.param((f"{_DAY} <= '2020-04-02'",), ("2020-03-31", "2020-05-31"), 12000, id="filter_ends_first"),
        pytest.param((f"{_DAY} >= '2020-03-31'",), ("2020-01-01", "2020-04-01"), 8000, id="bounds_end_first"),
        pytest.param((f"{_MONTH} = '2020-04-01'",), None, 12000, id="month"),
        pytest.param((f"{_MONTH} = '2020-04-01'",), ("2020-01-01", "2020-04-01"), 8000, id="month_and_bounds"),
        pytest.param((f"{_DAY} = '2020-02-01' OR {_DAY} = '2020-03-01'",), None, 8000, id="either_day"),
        pytest.param((f"{_DAY} >= '2020-04-01'",), None, 16000, id="open_ended"),
        pytest.param((f"{_DAY} < '2020-01-01'",), None, None, id="before_first_revenue"),
        pytest.param((f"{_DAY} = '1901-01-01'",), None, None, id="not_in_calendar"),
        # The group filter is part of the same expression, so the filter for the last day depends on both.
        pytest.param((f"{_DAY} <= '2020-04-02' AND {_USER} = 'u0004114'",), None, 9000, id="date_and_user"),
        # User u0004114 qualifies on every day, so the last day in the calendar is selected for that user alone.
        pytest.param((f"{_DAY} = '2020-04-02' OR {_USER} = 'u0004114'",), None, 13000, id="date_or_user"),
        # Without a time filter, all revenue is included.
        pytest.param((), None, 16000, id="no_filter"),
        pytest.param((f"{_USER} = 'u0004114'",), None, 13000, id="user_filter"),
    ],
)
def test_running_total_without_time_group(
    it_helpers: IntegrationTestHelpers,
    where_constraints: tuple[str, ...],
    bounds: Optional[tuple[str, str]],
    expected: Optional[int],
) -> None:
    """The result is the running total at the end of the last selected day, not a sum of daily running totals."""
    rows = _query_rows(
        it_helpers.ehat_engine, ("revenue_all_time",), where_constraints=where_constraints, bounds=bounds
    )
    assert rows == ((expected,),)


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    "where_constraints, bounds",
    [((f"{_DAY} BETWEEN '2020-03-31' AND '2020-04-02'",), None), ((), ("2020-03-31", "2020-04-02"))],
)
def test_running_total_by_group_without_time_group(
    it_helpers: IntegrationTestHelpers, where_constraints: tuple[str, ...], bounds: Optional[tuple[str, str]]
) -> None:
    """Each group has its own running total on the last day, even if the group has no facts in the range."""
    rows = _query_rows(it_helpers.ehat_engine, ("revenue_all_time",), ("user",), where_constraints, bounds)
    assert rows == (("u0004114", 9000), ("u0005432", 3000))


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    "where_constraints, bounds, last_day_only",
    [
        ((), ("2020-03-31", "2020-04-02"), True),
        ((f"{_MONTH} = '2020-04-01'",), None, True),
        # The last day depends on the user, and on names that aren't tracked, so all days are needed.
        ((f"{_DAY} <= '2020-04-02' AND {_USER} = 'u0004114'",), None, False),
        ((f"{_DAY} <= '2020-04-02' AND \"user\" = 'u0004114'",), None, False),
    ],
)
def test_running_total_reads_last_day_from_calendar(
    it_helpers: IntegrationTestHelpers,
    where_constraints: tuple[str, ...],
    bounds: Optional[tuple[str, str]],
    last_day_only: bool,
) -> None:
    """Facts are joined to one day, except if that day can't be found in the calendar alone."""
    sql = it_helpers.ehat_engine.explain(
        EhatQueryRequest.create(
            metric_names=("revenue_all_time",),
            where_constraints=where_constraints,
            time_constraint_start=datetime.datetime.fromisoformat(bounds[0]) if bounds else None,
            time_constraint_end=datetime.datetime.fromisoformat(bounds[1]) if bounds else None,
        )
    ).sql_statement.sql
    if ("LIMIT 1" in sql) is not last_day_only or ("OVER ()" in sql) is last_day_only:
        pytest.fail(f"Expected {last_day_only=} in:\n{sql}")


@pytest.mark.duckdb_only
def test_running_average_and_median_match_facts(
    it_helpers: IntegrationTestHelpers, simple_semantic_manifest: PydanticSemanticManifest
) -> None:
    """Each day has the average and median of all facts of the last 7 days, calculated here from the fact table."""
    weekly_metrics: list[dict[str, object]] = [
        {
            "name": f"weekly_{name}",
            "type": "cumulative",
            "type_params": {
                "cumulative_type_params": {"metric": {"name": name}, "window": {"count": 7, "granularity": "day"}}
            },
        }
        for name in ("average_booking_value", "median_booking_value")
    ]
    engine = _engine_with_metrics(it_helpers, simple_semantic_manifest, *weekly_metrics)
    schema = it_helpers.source_schema
    for metric_name, sql_function in (("average_booking_value", "AVG"), ("median_booking_value", "MEDIAN")):
        expected = it_helpers.sql_client.query(
            f"""
            SELECT c.ds, {sql_function}(b.booking_value)
            FROM {schema}.mf_time_spine c
            JOIN {schema}.fct_bookings b ON b.ds <= c.ds AND b.ds > c.ds - INTERVAL 7 DAY
            GROUP BY c.ds ORDER BY c.ds
            """
        )
        rows = _query_rows(engine, (f"weekly_{metric_name}",), ("metric_time",))
        days, values = zip(*rows)
        expected_days, expected_values = zip(*expected.rows)
        # Values can be added up in another order, which changes the last digit.
        if len(rows) < 7 or days != expected_days or values != pytest.approx(expected_values, rel=1e-12):
            pytest.fail(f"{metric_name}: {rows} != {expected.rows}")


@pytest.mark.duckdb_only
def test_running_total_with_other_metrics(it_helpers: IntegrationTestHelpers) -> None:
    """A simple metric in the same request still adds up the facts in the range."""
    rows = _query_rows(
        it_helpers.ehat_engine,
        ("revenue", "revenue_all_time"),
        where_constraints=(f"{_DAY} BETWEEN '2020-03-01' AND '2020-04-02'",),
    )
    assert rows == ((7000, 12000),)


@pytest.mark.duckdb_only
def test_running_total_filter_does_not_move_last_day(
    scd_it_helpers: IntegrationTestHelpers, scd_semantic_manifest_lookup: SemanticManifestLookup
) -> None:
    """No listing has a capacity of 2 on January 2, so don't fall back to the running total for January 1."""
    engine = _engine_with_metrics(
        scd_it_helpers,
        scd_semantic_manifest_lookup.semantic_manifest,
        _cumulative_metric("bookings_to_date", {"name": "bookings"}),
    )
    capacity_filter = "{{ Dimension('listing__capacity') }} = 2"
    january_1, january_2 = (
        _query_rows(engine, ("bookings_to_date",), where_constraints=(f"{_DAY} <= '{day}'", capacity_filter))
        for day in ("2020-01-01", "2020-01-02")
    )
    assert january_1 != ((None,),)
    assert january_2 == ((None,),)


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    "default_grain, where_constraints, bounds, expected",
    [
        # One user was archived at each hour from 01:00 to 12:00 on January 1.
        ("day", (f"{_DAY} = '2020-01-01'",), None, 12),
        ("day", (), ("2020-01-01", "2020-01-01"), 12),
        ("day", ("{{ TimeDimension('metric_time', 'hour') }} = '2020-01-01 02:00:00'",), None, 2),
        # Bounds are in hours if that is the default grain of the metric.
        ("hour", (), ("2020-01-01T01:00:00", "2020-01-01T02:00:00"), 2),
    ],
)
def test_hourly_running_total_without_time_group(
    it_helpers: IntegrationTestHelpers,
    simple_semantic_manifest: PydanticSemanticManifest,
    default_grain: str,
    where_constraints: tuple[str, ...],
    bounds: Optional[tuple[str, str]],
    expected: int,
) -> None:
    """Dates cover the whole last day, and hours end with the last selected hour."""
    metric = _cumulative_metric("archived_users_to_date", {"name": "simple_subdaily_metric_default_hour"})
    metric["time_granularity"] = default_grain
    engine = _engine_with_metrics(it_helpers, simple_semantic_manifest, metric)
    rows = _query_rows(engine, ("archived_users_to_date",), where_constraints=where_constraints, bounds=bounds)
    assert rows == ((expected,),)


@pytest.mark.duckdb_only
@pytest.mark.parametrize("filter_location", ["simple", "cumulative", "derived_input", "derived"])
def test_running_total_with_time_filter_in_definition(
    it_helpers: IntegrationTestHelpers, simple_semantic_manifest: PydanticSemanticManifest, filter_location: str
) -> None:
    """A date filter in any definition along the path to the simple input also selects the last day."""
    cumulative_input: dict[str, object] = {"name": "filtered_revenue"}
    simple = next(metric for metric in simple_semantic_manifest.metrics if metric.name == "revenue").copy(deep=True)
    simple.name = "filtered_input"
    cumulative = _cumulative_metric("filtered_revenue", {"name": "filtered_input"})
    derived: dict[str, object] = {
        "name": "derived_revenue",
        "type": "derived",
        "type_params": {"expr": "filtered_revenue", "metrics": [cumulative_input]},
    }
    predicate = f"{_DAY} <= '2020-04-02'"
    if filter_location == "simple":
        simple.filter = PydanticWhereFilterIntersection(
            where_filters=[PydanticWhereFilter(where_sql_template=predicate)]
        )
    else:
        locations = {"cumulative": cumulative, "derived_input": cumulative_input, "derived": derived}
        locations[filter_location]["filter"] = predicate
    engine = _engine_with_metrics(it_helpers, simple_semantic_manifest, simple.dict(), cumulative, derived)
    assert _query_rows(engine, ("derived_revenue",)) == ((12000,),)
    assert _query_rows(engine, ("derived_revenue",), where_constraints=(f"{_DAY} <= '2020-03-31'",)) == ((8000,),)


@pytest.mark.duckdb_only
def test_ratio_of_running_totals_without_time_group(
    it_helpers: IntegrationTestHelpers, simple_semantic_manifest: PydanticSemanticManifest
) -> None:
    """Both sides of a ratio use the last selected day."""
    user_revenue = {"name": "revenue_all_time", "filter": f"{_USER} = 'u0004114'", "alias": "user_revenue"}
    engine = _engine_with_metrics(
        it_helpers,
        simple_semantic_manifest,
        {
            "name": "user_share",
            "type": "ratio",
            "type_params": {"numerator": user_revenue, "denominator": {"name": "revenue_all_time"}},
        },
    )
    assert _query_rows(engine, ("user_share",), bounds=("2020-03-31", "2020-04-02")) == ((0.75,),)


@pytest.mark.parametrize("metric_name", ["trailing_2_months_revenue", "revenue_mtd"])
def test_windowed_running_total_requires_time_group(it_helpers: IntegrationTestHelpers, metric_name: str) -> None:
    """A date filter doesn't change that running totals with a window or grain-to-date need a time group."""
    with pytest.raises(InvalidQueryException, match="metric_time"):
        _query_rows(it_helpers.ehat_engine, (metric_name,), where_constraints=(f"{_DAY} = '2020-04-02'",))


@pytest.mark.duckdb_only
@pytest.mark.parametrize(
    "time_name, alias",
    [("metric_time", None), ("revenue_instance__ds", None), ("revenue_instance__ds", "closing_month")],
)
def test_running_total_grouped_by_month(
    it_helpers: IntegrationTestHelpers, time_name: str, alias: Optional[str]
) -> None:
    """A date filter with a time group still returns a running total per period."""
    result = it_helpers.ehat_engine.query(
        EhatQueryRequest.create(
            metric_names=["revenue_all_time"],
            group_by=[TimeDimensionParameter(name=time_name, grain="month", alias=alias)],
            where_constraints=["{{ TimeDimension('" + time_name + "', 'day') }} BETWEEN '2020-04-02' AND '2020-04-30'"],
        )
    ).result_df
    assert result is not None
    assert tuple(result.column_names) == (alias or f"{time_name}__month", "revenue_all_time")
    assert result.rows == ((datetime.datetime(2020, 4, 1), 12000),)
