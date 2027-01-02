"""Check `EhatCompiler`, and the lists that ehat gives for a user to choose from, with the SF Civic definitions."""
from __future__ import annotations

import logging
from typing import List, Optional, Sequence, Tuple, Union

import pytest

from ehat.compiler import EhatCompiler
from ehat.compiler_models import (
    AffectedBucketsResult,
    ChangedDates,
    DateRange,
    EhatQueryError,
    FilterMetricTimeGrain,
    NameAndGrain,
    ReachableDimension,
    SavedQueryGroupBy,
    SavedQueryOrderBy,
    UnreachableDimension,
)
from ehat.data_table.ehat_table import EhatDataTable
from ehat.engine.ehat_engine import EhatEngine, GroupByOrderByAttribute
from ehat.engine.models import Dimension, Entity
from ehat.protocols.sql_client import SqlEngine
from ehat_semantic_interfaces.implementations.saved_query import PydanticSavedQuery, PydanticSavedQueryQueryParams
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from tests_ehat.fixtures.sql_clients.ddl_sql_client import SqlClientWithDDLMethods
from tests_ehat.sf_civic.expected_results import ExpectedResult, load_expected_results
from tests_ehat.sql.compare_data_table import check_data_tables_are_equal

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.duckdb_only


@pytest.fixture(scope="module")
def compiler(sf_civic_manifest: PydanticSemanticManifest) -> EhatCompiler:  # noqa: D103
    return EhatCompiler(sf_civic_manifest, SqlEngine.DUCKDB)


@pytest.mark.parametrize("case", load_expected_results(), ids=lambda case: case.name)
def test_result(
    sf_civic_engine: EhatEngine,
    sf_civic_manifest: PydanticSemanticManifest,
    ddl_sql_client: SqlClientWithDDLMethods,
    compiler: EhatCompiler,
    case: ExpectedResult,
) -> None:
    """The compiler's SQL returns the same rows as the engine. `sf_civic_engine` is here because it loads the tables."""
    if case.has_order(sf_civic_manifest) or case.has_limit(sf_civic_manifest) or case.min_max_only:
        pytest.skip("The compiler leaves these to the caller")
    result = compiler.compile(
        metrics=case.metrics or (),
        group_by=case.group_by or (),
        where=case.where or (),
        time_constraint_start=case.start_time,
        time_constraint_end=case.end_time,
        saved_query=case.saved_query,
    )
    assert result.output_columns == case.columns
    check_data_tables_are_equal(
        expected_table=EhatDataTable.create_from_rows(column_names=case.columns, rows=case.rows),
        actual_table=ddl_sql_client.query(result.sql),
        ignore_order=True,
    )


@pytest.mark.parametrize(
    "metric, group_by, where, code, item, candidate, competing_path",
    (
        ("traffic_crash", (), (), "UNKNOWN_METRIC", "traffic_crash", "traffic_crashes", None),
        (
            "traffic_crashes",
            ("geo__neighborhood__neighborhood_nam",),
            (),
            "INVALID_DIMENSION",
            "geo__neighborhood__neighborhood_nam",
            "geo__neighborhood__neighborhood_name",
            None,
        ),
        (
            "bart_selected_pair_trips",
            ("neighborhood",),
            (),
            "AMBIGUOUS_JOIN_PATH",
            "neighborhood",
            None,
            "origin_station__geo__neighborhood",
        ),
        ("traffic_crashes", (), ("{{ Dimension(",), "INVALID_FILTER_SYNTAX", None, None, None),
        (
            "rolling_7d_cases_311",
            ("case_311__service_name",),
            (),
            "INVALID_QUERY",
            "rolling_7d_cases_311",
            "metric_time",
            None,
        ),
    ),
)
def test_error(
    compiler: EhatCompiler,
    metric: str,
    group_by: Sequence[str],
    where: Sequence[str],
    code: str,
    item: Optional[str],
    candidate: Optional[str],
    competing_path: Optional[str],
) -> None:
    """An error says which name is wrong and what to use instead."""
    with pytest.raises(EhatQueryError) as exception_info:
        compiler.compile((metric,), group_by, where)
    error = exception_info.value
    assert (error.code, error.offending_item) == (code, item)
    assert error.candidates == () if candidate is None else candidate in error.candidates
    assert error.competing_paths == () if competing_path is None else competing_path in error.competing_paths


_BUILDING_PERMITS = "sf_civic_core.fct_building_permits"
_CASES_311 = "sf_civic_core.fct_311_cases"
_PARKING = "sf_civic_core.fct_parking_transactions"


@pytest.mark.parametrize(
    "metric, grain, change, expected_ranges, expected_reason",
    (
        ("permits_filed", "month", (_BUILDING_PERMITS, "filed_date"), (("2026-01-01", "2026-02-01"),), None),
        # The day itself and the six days after it.
        ("rolling_7d_cases_311", "day", (_CASES_311, "opened_date"), (("2026-01-30", "2026-02-06"),), None),
        # Until the end of the month.
        ("mtd_parking_revenue_usd", "day", (_PARKING, "session_date"), (("2026-01-30", "2026-02-01"),), None),
        ("parking_revenue_prev_month", "month", (_PARKING, "session_date"), (("2026-02-01", "2026-03-01"),), None),
        # January and February, which is compared with January.
        ("parking_revenue_mom_change", "month", (_PARKING, "session_date"), (("2026-01-01", "2026-03-01"),), None),
        (
            "all_time_parking_revenue_usd",
            "day",
            (_PARKING, "session_date"),
            (),
            "unbounded_cumulative_requires_full_rebuild",
        ),
        (
            "permit_30d_conversion_rate",
            "month",
            (_BUILDING_PERMITS, "filed_date"),
            (),
            "conversion_metric_requires_full_rebuild",
        ),
        (
            "permits_filed",
            "month",
            ("sf_civic_core.dim_neighborhoods", "updated_date"),
            (),
            "dimension_or_unknown_relation_changed:sf_civic_core.dim_neighborhoods",
        ),
    ),
)
def test_affected_periods(
    sf_civic_manifest: PydanticSemanticManifest,
    metric: str,
    grain: str,
    change: Tuple[str, str],
    expected_ranges: Sequence[Tuple[str, str]],
    expected_reason: Optional[str],
) -> None:
    """Which periods have to be calculated again after a change on January 30."""
    manifest = sf_civic_manifest.copy(deep=True)
    for semantic_model in manifest.semantic_models:
        semantic_model.node_relation.schema_name = "sf_civic_core"
    manifest.saved_queries.append(
        PydanticSavedQuery(
            name="by_period",
            query_params=PydanticSavedQueryQueryParams(
                metrics=[metric], group_by=[f"TimeDimension('metric_time', '{grain}')"]
            ),
        )
    )
    relation, time_column = change
    result = EhatCompiler(manifest, SqlEngine.DUCKDB).map_affected_buckets(
        "by_period", (ChangedDates(relation, time_column, ("2026-01-30",)),)
    )
    assert result == AffectedBucketsResult(
        full_rebuild_required=expected_reason is not None,
        ranges=tuple(DateRange(*item) for item in expected_ranges),
        reason=expected_reason,
    )


def test_queryable_names(compiler: EhatCompiler) -> None:  # noqa: D103
    names = compiler.queryable_names()
    assert {"neighborhood__neighborhood_name", "permit__permit_status"} <= names.dimension_names
    assert {"permit", "neighborhood", "origin_station"} <= names.entity_names
    assert {NameAndGrain("metric_time", "day"), NameAndGrain("bike_ride_hr__trip_started_hour", "hour")} <= set(
        names.time_dimension_grains
    )


def test_saved_queries(sf_civic_manifest: PydanticSemanticManifest, compiler: EhatCompiler) -> None:
    """All of them can be used, and one is checked in detail."""
    name_to_saved_query = {saved_query.name: saved_query for saved_query in compiler.saved_queries()}
    assert set(name_to_saved_query) == {saved_query.name for saved_query in sf_civic_manifest.saved_queries}
    assert {
        name: item.unsupported_reason for name, item in name_to_saved_query.items() if item.unsupported_reason
    } == {}
    top_services = name_to_saved_query["sq_311_top_services"]
    assert top_services.metrics == ("cases_311_opened",)
    assert top_services.group_by == (
        SavedQueryGroupBy("dimension", "case_311__service_name", None, None, "case_311__service_name"),
    )
    assert top_services.order_by == (
        SavedQueryOrderBy("cases_311_opened", True),
        SavedQueryOrderBy("case_311__service_name", False),
    )
    assert top_services.limit == 10


def test_resolve(compiler: EhatCompiler) -> None:
    """The metrics are resolved to the ones they are built from."""
    result = compiler.resolve(
        ("rainy_day_bike_ride_share", "parking_revenue_mom_change"),
        ("metric_time__month",),
        ("{{ TimeDimension('metric_time', 'day') }} > '2026-01-01'",),
    )
    assert result.base_metric_names == ("bike_rides", "parking_revenue_usd")
    assert result.base_grains == ("day",)
    assert result.group_by_grains == (NameAndGrain("metric_time", "month"),)
    assert result.filter_metric_time_grains == (
        FilterMetricTimeGrain(("parking_revenue_mom_change", "rainy_day_bike_ride_share"), "day", ("day",)),
    )


def test_inspect_graph(compiler: EhatCompiler) -> None:
    """Crashes and permits have a place, but only crashes have an intersection."""
    result = compiler.inspect_graph(
        ("traffic_crashes", "permits_filed"),
        ("neighborhood__neighborhood_name", "metric_time__month", "intersection__neighborhood"),
    )
    assert result.reachable == (
        ReachableDimension("neighborhood__neighborhood_name", ("geo", "neighborhood"), ()),
        ReachableDimension("metric_time__month", (), ("month", "quarter", "year")),
    )
    assert result.unreachable == (UnreachableDimension("intersection__neighborhood", "INVALID_DIMENSION", ()),)


def test_lists(sf_civic_engine: EhatEngine, sf_civic_manifest: PydanticSemanticManifest) -> None:
    """What a user can choose from, for all metrics and for two of them."""
    assert [metric.name for metric in sf_civic_engine.list_metrics(include_dimensions=False)] == sorted(
        metric.name for metric in sf_civic_manifest.metrics if not metric.type_params.is_private
    )
    assert [saved_query.name for saved_query in sf_civic_engine.list_saved_queries()] == sorted(
        saved_query.name for saved_query in sf_civic_manifest.saved_queries
    )
    metric_names = ["traffic_crashes", "permits_filed"]
    dimension_names = {dimension.dunder_name for dimension in sf_civic_engine.list_dimensions(metric_names)}
    assert "geo__neighborhood__neighborhood_name" in dimension_names
    assert "intersection__neighborhood__neighborhood_name" not in dimension_names
    assert "intersection__neighborhood__neighborhood_name" in {
        dimension.dunder_name for dimension in sf_civic_engine.list_dimensions(metric_names[:1])
    }
    assert {"geo", "tenant"} <= {entity.name for entity in sf_civic_engine.entities_for_metrics(metric_names)}
    group_bys = sf_civic_engine.list_group_bys(metric_names)
    assert dimension_names < {item.default_search_and_sort_attribute for item in group_bys}
    assert "intersection__intersection_name" in {
        item.default_search_and_sort_attribute for item in sf_civic_engine.list_group_bys()
    }


@pytest.mark.parametrize("metric_names", (None, ["traffic_crashes", "permits_filed"]))
def test_order_of_lists(sf_civic_engine: EhatEngine, metric_names: Optional[List[str]]) -> None:
    """The lists are in the order of the names, or of the semantic models first."""
    by_model = GroupByOrderByAttribute.SEMANTIC_MODEL_NAME
    lists: Sequence[Tuple[Sequence[Union[Dimension, Entity]], Sequence[Union[Dimension, Entity]]]] = (
        (sf_civic_engine.list_dimensions(metric_names), sf_civic_engine.list_dimensions(metric_names, by_model)),
        (
            sf_civic_engine.list_group_bys(metric_names),
            sf_civic_engine.list_group_bys(metric_names, order_by=by_model),
        ),
    )
    for items_by_name, items_by_model in lists:
        names = [item.default_search_and_sort_attribute for item in items_by_name]
        assert len(names) > 1 and names == sorted(names)
        models_and_names = [
            (
                item.semantic_model_reference.semantic_model_name if item.semantic_model_reference else "",
                item.default_search_and_sort_attribute,
            )
            for item in items_by_model
        ]
        assert models_and_names == sorted(models_and_names)
        # Otherwise, both orders would be the same, and this would show nothing.
        assert [name for _, name in models_and_names] != names
        assert sorted(name for _, name in models_and_names) == names


def test_dimension_values(sf_civic_engine: EhatEngine) -> None:
    """No crash has a place in Marina."""
    assert sf_civic_engine.get_dimension_values(
        ["traffic_crashes"], get_group_by_values="geo__neighborhood__neighborhood_name"
    ) == ["Castro", "Mission", "None"]
