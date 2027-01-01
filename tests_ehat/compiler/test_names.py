"""Tests the methods of `EhatCompiler` that describe a manifest, without generating SQL."""

from __future__ import annotations

import logging
from copy import deepcopy

import pytest

from ehat import (
    EhatCompiler,
    EhatQueryError,
    FilterMetricTimeGrain,
    NameAndGrain,
    ReachableDimension,
    ResolvedQuerySpec,
    ResolvedSavedQuery,
    SavedQueryExport,
    SavedQueryFilterItem,
    SavedQueryGroupBy,
    SavedQueryOrderBy,
    UnreachableDimension,
)
from ehat_semantic_interfaces.implementations.elements.measure import PydanticMeasure
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from ehat_semantic_interfaces.type_enums import AggregationType

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.duckdb_only


def test_queryable_names(shop_compiler: EhatCompiler) -> None:
    """Each entity role qualifies the dimensions of its entity."""
    names = shop_compiler.queryable_names()
    assert names.dimension_names == {
        "order__channel",
        "user__country",
        "buyer__country",
        "seller__country",
        "region__region_name",
    }
    assert names.entity_names == {"order", "user", "buyer", "seller", "region", "visit", "signup"}
    assert NameAndGrain("metric_time", "day") in names.time_dimension_grains
    assert NameAndGrain("buyer__joined_at", "month") in names.time_dimension_grains


def test_saved_queries(shop_compiler: EhatCompiler) -> None:
    """All parts of a saved query are resolved, including a metric in the group-by items."""
    saved_queries = {saved_query.name: saved_query for saved_query in shop_compiler.saved_queries()}
    assert saved_queries["big_sellers"] == ResolvedSavedQuery(
        name="big_sellers",
        description="Orders on the web of sellers, by the total revenue of each",
        metrics=("revenue", "order_count"),
        group_by=(
            SavedQueryGroupBy("time_dimension", "metric_time", "week", None, "metric_time__week"),
            SavedQueryGroupBy("dimension", "buyer__region__region_name", None, None, "buyer__region__region_name"),
            SavedQueryGroupBy("entity", "seller", None, None, "seller"),
            SavedQueryGroupBy("metric", "revenue", None, None, "seller__revenue"),
        ),
        where_filters=("{{ Dimension('order__channel') }} = 'web'",),
        where_filter_items=(
            SavedQueryFilterItem("dimension", "order__channel"),
            SavedQueryFilterItem("entity", "seller"),
        ),
        order_by=(SavedQueryOrderBy("revenue", descending=True), SavedQueryOrderBy("seller", descending=False)),
        limit=5,
        exports=(SavedQueryExport("big_sellers_table", "table", schema_name="marts", alias="sellers"),),
    )
    assert saved_queries["daily_margin"].unsupported_reason is None


def test_unsupported_saved_query(shop_manifest: PydanticSemanticManifest) -> None:
    """A saved query that can't be used has a reason, and the other ones still work."""
    manifest = deepcopy(shop_manifest)
    saved_query = next(saved_query for saved_query in manifest.saved_queries if saved_query.name == "daily_revenue")
    saved_query.query_params.metrics = ["cost"]
    results = {result.name: result for result in EhatCompiler(manifest, "duckdb").saved_queries()}
    unsupported_result = results.pop("daily_revenue")
    assert "private" in (unsupported_result.unsupported_reason or "")
    assert unsupported_result.metrics == ()
    assert {result.unsupported_reason for result in results.values()} == {None}


def test_resolve(shop_compiler: EhatCompiler) -> None:
    """The result has the private inputs and the filter in the definition of a metric."""
    where = ["{{ TimeDimension('metric_time', 'week') }} > '2024-01-01'"]
    assert shop_compiler.resolve(["margin"], ["metric_time__month", "buyer__country"], where) == ResolvedQuerySpec(
        base_metric_names=("cost", "revenue"),
        base_grains=("day",),
        group_by_grains=(NameAndGrain("metric_time", "month"),),
        filter_metric_time_grains=(FilterMetricTimeGrain(("margin",), "week", ("day",)),),
    )
    assert shop_compiler.resolve(["us_revenue"]).filter_metric_time_grains == (
        FilterMetricTimeGrain(("us_revenue",), "month", ("day",)),
    )
    assert shop_compiler.resolve(["signup_rate"]).base_metric_names == ("signups", "visits")


def test_inspect_graph(shop_compiler: EhatCompiler) -> None:
    """Only names that all metrics can be grouped by are reachable."""
    result = shop_compiler.inspect_graph(
        ["revenue", "margin"],
        ["seller__region__region_name", "metric_time__month", "metric_time__week", "order", "user__country", "nothing"],
    )
    assert result.reachable == (
        ReachableDimension("seller__region__region_name", ("seller", "region"), ()),
        ReachableDimension("metric_time__month", (), ("month", "quarter", "year")),
        # A week can be in two months.
        ReachableDimension("metric_time__week", (), ("week",)),
        ReachableDimension("order", (), ()),
    )
    assert result.unreachable == (
        UnreachableDimension("user__country", "INVALID_DIMENSION", ()),
        UnreachableDimension("nothing", "INVALID_DIMENSION", ()),
    )
    assert [item.dim_name for item in shop_compiler.inspect_graph(["visits"], ["user__country"]).reachable] == [
        "user__country"
    ]


def test_ambiguous_path(simple_multi_hop_join_manifest: PydanticSemanticManifest) -> None:
    """A name that is reached in two ways lists both, and each of them works."""
    compiler = EhatCompiler(simple_multi_hop_join_manifest, "duckdb")
    paths = ("entity_1__entity_0__country", "entity_2__entity_0__country")
    metric_names = ["entity_1_and_entity_2_metric"]
    result = compiler.inspect_graph(metric_names, ["entity_0__country", *paths])
    assert result.unreachable == (UnreachableDimension("entity_0__country", "AMBIGUOUS_JOIN_PATH", paths),)
    assert tuple(item.dim_name for item in result.reachable) == paths

    with pytest.raises(EhatQueryError) as exception_info:
        compiler.compile(metric_names, ["entity_0__country"])
    assert exception_info.value.code == "AMBIGUOUS_JOIN_PATH"
    assert exception_info.value.offending_item == "entity_0__country"
    assert exception_info.value.competing_paths == paths


def test_private_metrics(shop_compiler: EhatCompiler) -> None:
    """A private metric can be an input of a public one, but not part of a query."""
    grouped_cost = "Metric('cost', group_by=['seller'])"
    queries: tuple[tuple[list[str], list[str], list[str]], ...] = (
        (["cost"], [], []),
        (["revenue", "COST"], ["metric_time__day"], []),
        (["revenue"], [grouped_cost], []),
        (["revenue"], [], ["{{ " + grouped_cost + " }} > 1"]),
    )
    for metrics, group_by, where in queries:
        with pytest.raises(EhatQueryError) as exception_info:
            shop_compiler.compile(metrics, group_by, where)
        assert exception_info.value.code == "PRIVATE_METRIC"
        with pytest.raises(EhatQueryError) as exception_info:
            shop_compiler.resolve(metrics, group_by, where)
        assert exception_info.value.code == "PRIVATE_METRIC"
    assert shop_compiler.inspect_graph(["cost"], ["order__channel"]).unreachable == (
        UnreachableDimension("order__channel", "PRIVATE_METRIC", ()),
    )

    assert "SUM(cost) AS cost" in shop_compiler.compile(["margin"]).sql
    assert shop_compiler.compile(["cost_share"]).output_columns == ("cost_share",)

    # Suggestions don't reveal the name either.
    with pytest.raises(EhatQueryError) as exception_info:
        shop_compiler.compile(["costs"])
    assert exception_info.value.code == "UNKNOWN_METRIC"
    assert "cost_share" in exception_info.value.candidates
    assert "cost" not in exception_info.value.candidates


def test_validate(shop_manifest: PydanticSemanticManifest, shop_compiler: EhatCompiler) -> None:
    """Problems with a manifest are returned by `validate()`, and queries fail without the details."""
    assert not shop_compiler.validate().has_errors

    invalid_manifest = deepcopy(shop_manifest)
    invalid_manifest.metrics = [metric for metric in invalid_manifest.metrics if metric.name != "revenue"]
    no_time_spine_manifest = deepcopy(shop_manifest)
    no_time_spine_manifest.project_configuration.time_spines = []
    # Only the transformation that creates a metric for the measure finds this.
    duplicate_name_manifest = deepcopy(shop_manifest)
    duplicate_name_manifest.semantic_models[0].measures = [
        PydanticMeasure(name="margin", agg=AggregationType.SUM, expr="amount", create_metric=True)
    ]
    for compiler, text in (
        (EhatCompiler(invalid_manifest, "duckdb"), "revenue"),
        (EhatCompiler(duplicate_name_manifest, "duckdb"), "same name as a measure"),
        (EhatCompiler(no_time_spine_manifest, "duckdb"), "time spine"),
        (EhatCompiler.from_manifest_json("{", "duckdb"), "can't be parsed"),
        (EhatCompiler.from_manifest_json('{"metrics": 1}', "duckdb"), "can't be parsed"),
    ):
        result = compiler.validate()
        assert result.has_errors
        assert any(
            text in f"{issue.message} {issue.detail}" for issue in result.issues if issue.level == "ERROR"
        ), result.issues
        with pytest.raises(EhatQueryError) as exception_info:
            compiler.compile(["order_count"])
        assert exception_info.value.code == "INVALID_MANIFEST"
        assert exception_info.value.message == "The semantic manifest is not valid"
