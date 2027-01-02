"""Check the errors and lists for the dimensions in `examples/sf_civic/calculated_dimensions.yml`."""
from __future__ import annotations

import logging
from typing import Mapping, Optional, Sequence

import pytest
from ehat_semantics.naming.linkable_spec_name import StructuredLinkableSpecName

from ehat.compiler import EhatCompiler
from ehat.compiler_models import ChangedDates, EhatQueryError
from ehat.engine.ehat_engine import EhatEngine
from ehat.protocols.sql_client import SqlClient, SqlEngine
from ehat_semantic_interfaces.implementations.elements.dimension import PydanticDimension
from ehat_semantic_interfaces.implementations.saved_query import PydanticSavedQuery, PydanticSavedQueryQueryParams
from ehat_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.duckdb_only

_NAME = "permit__has_failed_inspection"


def _copy_with_dimension(
    manifest: PydanticSemanticManifest, model_name: str, dimension: Mapping[str, object]
) -> PydanticSemanticManifest:
    copied_manifest = manifest.copy(deep=True)
    (semantic_model,) = (model for model in copied_manifest.semantic_models if model.name == model_name)
    semantic_model.dimensions = [*semantic_model.dimensions, PydanticDimension.parse_obj(dimension)]
    return copied_manifest


@pytest.mark.parametrize(
    "group_by, item",
    (
        (("permit", _NAME), None),
        # There is no way from a permit to a BART trip.
        (("bart_od_hour", _NAME), _NAME),
        # No table has a row for each district, so it isn't known which ones to list.
        ((_NAME, "assembly_district__number_of_precincts"), "assembly_district__number_of_precincts"),
    ),
)
def test_query_without_metrics(
    sf_civic_manifest: PydanticSemanticManifest, group_by: Sequence[str], item: Optional[str]
) -> None:
    """If a query needs a metric, the error and the saved query name the dimension."""
    manifest = _copy_with_dimension(
        sf_civic_manifest,
        "election_precincts",
        {
            "name": "number_of_precincts",
            "type": "categorical",
            "aggregation": {"per": "assembly_district", "agg": "count"},
        },
    )
    manifest.saved_queries.append(
        PydanticSavedQuery(
            name="without_metrics",
            query_params=PydanticSavedQueryQueryParams(
                metrics=[],
                group_by=[f"Dimension('{name}')" if "__" in name else f"Entity('{name}')" for name in group_by],
            ),
        )
    )
    compiler = EhatCompiler(manifest, SqlEngine.DUCKDB)
    (saved_query,) = (saved_query for saved_query in compiler.saved_queries() if saved_query.name == "without_metrics")
    if item is None:
        assert compiler.compile((), group_by).output_columns == tuple(group_by)
        assert saved_query.unsupported_reason is None
        return
    with pytest.raises(EhatQueryError) as exception_info:
        compiler.compile((), group_by)
    error = exception_info.value
    assert (error.code, error.offending_item) == ("INVALID_QUERY", item)
    assert saved_query.unsupported_reason == error.message


def test_names(sf_civic_engine: EhatEngine, sf_civic_manifest: PydanticSemanticManifest) -> None:
    """The dimension belongs to the permit, and not to the inspections that it's calculated from."""
    dimension_names = {dimension.dunder_name for dimension in sf_civic_engine.list_dimensions()}
    queryable_names = EhatCompiler(sf_civic_manifest, SqlEngine.DUCKDB).queryable_names()
    for name, is_expected in ((_NAME, True), ("dbi_inspection__has_failed_inspection", False)):
        assert (name in dimension_names) is is_expected
        assert (name in queryable_names.dimension_names) is is_expected
        assert sf_civic_engine.group_by_exists(StructuredLinkableSpecName.from_name(name, ())) is is_expected


@pytest.mark.parametrize("has_dimension", (False, True))
def test_changed_inspections(sf_civic_manifest: PydanticSemanticManifest, has_dimension: bool) -> None:
    """A failed inspection also moves the permit's inspections in other months to another group."""
    manifest = sf_civic_manifest.copy(deep=True)
    group_by = ["TimeDimension('metric_time', 'month')", *([f"Dimension('{_NAME}')"] if has_dimension else [])]
    manifest.saved_queries.append(
        PydanticSavedQuery(
            name="by_month",
            query_params=PydanticSavedQueryQueryParams(metrics=["dbi_inspection_lines_total"], group_by=group_by),
        )
    )
    schema_name = manifest.semantic_models[0].node_relation.schema_name
    changed_dates = ChangedDates(f"{schema_name}.fct_building_inspections", "appointment_date", ("2026-01-30",))
    result = EhatCompiler(manifest, SqlEngine.DUCKDB).map_affected_buckets("by_month", (changed_dates,))
    assert result.full_rebuild_required is has_dimension


@pytest.mark.parametrize(
    "model_name, settings, message",
    (
        ("dbi_inspection_lines", {"aggregation": {"per": "permit", "agg": "max_by"}}, "`max_by` needs an `order_by`"),
        (
            "dbi_inspection_lines",
            {"aggregation": {"per": "permit", "agg": "max", "order_by": "result"}},
            "`max` can't have an `order_by`",
        ),
        (
            "dbi_inspection_lines",
            {"expr": "result", "aggregation": {"per": "permit", "agg": "count"}},
            "`count` counts",
        ),
        ("dbi_inspection_lines", {"aggregation": {"per": "permit", "agg": "any"}}, "`any` needs an `expr`"),
        ("fire_ems_calls", {"aggregation": {"per": "geo", "agg": "percentile"}}, "`percentile` needs a `percentile`"),
        (
            "fire_ems_calls",
            {"aggregation": {"per": "geo", "agg": "percentile", "percentile": 90}},
            "The `percentile` is 90.0, but it has to be more than 0 and less than 1",
        ),
        (
            "fire_ems_calls",
            {"aggregation": {"per": "geo", "agg": "median", "percentile": 0.9}},
            "`median` can't have a `percentile`",
        ),
        (
            "dbi_inspection_lines",
            {
                "type": "time",
                "type_params": {"time_granularity": "day"},
                "aggregation": {"per": "permit", "agg": "count"},
            },
            "`count` isn't a time",
        ),
        (
            "dbi_inspection_lines",
            {"is_partition": True, "aggregation": {"per": "permit", "agg": "max"}},
            "The dimension can't be a partition",
        ),
        (
            "dbi_inspection_lines",
            {"aggregation": {"per": "station", "agg": "max"}},
            "`per: station` has to be a foreign",
        ),
        # Each business has a row for every time that something about it changed.
        (
            "businesses_scd2",
            {"aggregation": {"per": "geo", "agg": "count"}},
            "has rows that are only valid for a period",
        ),
        # The week isn't an entity with a column, so several rows can't be told apart.
        (
            "city_pulse_weekly_mf",
            {"aggregation": {"per": "neighborhood", "agg": "max_by", "order_by": "week_start"}},
            "`max_by` needs a primary or unique entity",
        ),
        # The permits have a dimension with this name.
        (
            "dbi_inspection_lines",
            {"name": "permit_status", "aggregation": {"per": "permit", "agg": "max"}},
            "The name `permit__permit_status` has more than one definition",
        ),
    ),
)
def test_invalid_definition(
    sf_civic_manifest: PydanticSemanticManifest, model_name: str, settings: Mapping[str, object], message: str
) -> None:
    """The message says what to change."""
    manifest = _copy_with_dimension(
        sf_civic_manifest, model_name, {"name": "some_value", "type": "categorical", **settings}
    )
    issues = EhatCompiler(manifest, SqlEngine.DUCKDB).validate().issues
    assert any(message in issue.message for issue in issues if issue.level == "ERROR"), issues


_MEDIAN_MINUTES = {
    "name": "median_response_minutes",
    "type": "categorical",
    "expr": "CAST(response_time_seconds / 60 AS DECIMAL(10, 0))",
    "aggregation": {"per": "tenant", "agg": "median"},
}


def test_median_of_decimals(
    ddl_sql_client: SqlClient, sf_civic_engine: EhatEngine, sf_civic_manifest: PydanticSemanticManifest
) -> None:
    """The calls in Central took 3 and 4 minutes. Without a cast, DuckDB returns 3 for a DECIMAL without decimals."""
    manifest = _copy_with_dimension(sf_civic_manifest, "fire_ems_calls", _MEDIAN_MINUTES)
    sql = EhatCompiler(manifest, SqlEngine.DUCKDB).compile((), ("tenant", "tenant__median_response_minutes")).sql
    rows = {tenant: value for tenant, value in ddl_sql_client.query(sql).rows}
    assert rows == {"tenant_south": 2, "tenant_central": 3.5, "tenant_nw": None}


def test_percentiles_in_redshift(sf_civic_manifest: PydanticSemanticManifest) -> None:
    """All percentiles in a SELECT have to be for the same values, so those of seconds and minutes are in two steps."""
    manifest = _copy_with_dimension(sf_civic_manifest, "fire_ems_calls", _MEDIAN_MINUTES)
    names = ("median_response_seconds", "p90_response_seconds", "median_response_minutes")
    sql = EhatCompiler(manifest, SqlEngine.REDSHIFT).compile((), tuple(f"tenant__{name}" for name in names)).sql
    assert sorted(select.count("PERCENTILE_CONT(") for select in sql.split("SELECT"))[-3:] == [0, 1, 2]


@pytest.mark.parametrize("expr", ("EXISTS(permit__dbi_inspection_lines WHERE is_failed = 1)", "EXISTS(permit__"))
def test_exists_in_definition(sf_civic_manifest: PydanticSemanticManifest, expr: str) -> None:
    """`EXISTS` is only for filters, and a dimension with an `aggregation` is the way to do this in a definition."""
    manifest = _copy_with_dimension(
        sf_civic_manifest, "building_permits", {"name": "some_value", "type": "categorical", "expr": expr}
    )
    with pytest.raises(EhatQueryError) as exception_info:
        EhatCompiler(manifest, SqlEngine.DUCKDB).compile(("permits_filed",))
    assert exception_info.value.code == "INVALID_MANIFEST"
