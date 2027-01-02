#!/usr/bin/env python3
"""Modular suite & individual-source resolver for `sf_civic`.

Lets developers run lightweight slices (e.g. `--suite muni`, `--suite baywheels`,
`--suite transit`, `--sources muni,baywheels`) for fast smoke tests, or `--suite full`
for the full San Francisco civic and mobility warehouse.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pack_registry import load_packs

ROOT_DIR = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT_DIR / "sources_manifest.yml"

GEO_SPINE_TABLES: tuple[str, ...] = (
    "raw_street_blocks",
    "raw_neighborhoods",
    "raw_supervisor_districts",
    "raw_police_precincts",
)

# Direct raw dependencies for individual raw tables (expanded transitively for BOTH --suite and --sources!)
TABLE_EXTRA_DEPS: dict[str, list[str]] = {
    "raw_street_blocks": ["raw_neighborhoods", "raw_supervisor_districts", "raw_police_precincts", "raw_election_precincts"],
    "raw_neighborhoods": ["raw_street_blocks", "raw_supervisor_districts", "raw_police_precincts"],
    "raw_police_precincts": ["raw_neighborhoods", "raw_supervisor_districts", "raw_street_blocks"],
    "raw_muni_stops": [*GEO_SPINE_TABLES],
    "raw_bike_trips": [*GEO_SPINE_TABLES],
    "raw_bike_network": [*GEO_SPINE_TABLES],
    "raw_parking_meters": [*GEO_SPINE_TABLES],
    "raw_parking_transactions": [*GEO_SPINE_TABLES, "raw_parking_meters"],
    "raw_traffic_signals": [*GEO_SPINE_TABLES],
    "raw_addresses": [*GEO_SPINE_TABLES],
    "raw_businesses": [*GEO_SPINE_TABLES, "raw_addresses"],
    "raw_traffic_crashes": [*GEO_SPINE_TABLES, "raw_traffic_signals", "raw_police_precincts", "raw_bike_network"],
    "raw_sfpd_incidents": [*GEO_SPINE_TABLES, "raw_police_precincts", "raw_traffic_signals"],
    "raw_311_cases": [*GEO_SPINE_TABLES, "raw_police_precincts", "raw_addresses"],
    "raw_fire_ems_calls": [*GEO_SPINE_TABLES, "raw_police_precincts"],
    "raw_building_permits": [*GEO_SPINE_TABLES, "raw_addresses", "raw_parcel_locations"],
    "raw_evictions": [*GEO_SPINE_TABLES],
}

# Mapping: core/mart dbt model -> set of raw tables that must be populated (non-stub) for it to be active
MODEL_REQUIRED_RAW: dict[str, set[str]] = {
    "sf_neighborhood_precincts": set(),
    "dim_time_spine": set(),
    "dim_time_spine_hourly": set(),
    "dim_tenants": set(),
    "dim_conformance_scd2": set(),
    "dim_conformance_scd2_overlap": set(),
    "fct_conformance_edge_cases": set(),
    "dim_supervisor_districts": {"raw_supervisor_districts"},
    "dim_police_precincts": {"raw_police_precincts"},
    "dim_neighborhoods": {"raw_neighborhoods"},
    "dim_street_blocks": {"raw_street_blocks", "raw_neighborhoods", "raw_supervisor_districts"},
    "dim_geo_hierarchy": {"raw_street_blocks", "raw_neighborhoods", "raw_supervisor_districts", "raw_police_precincts"},
    "dim_intersections": {"raw_street_blocks", "raw_traffic_signals"},
    "dim_addresses": {"raw_addresses", "raw_street_blocks"},
    "dim_muni_stops": {"raw_muni_stops", "raw_street_blocks"},
    "dim_muni_routes": {"raw_muni_routes"},
    "dim_parking_meters": {"raw_parking_meters", "raw_street_blocks"},
    "dim_businesses_scd2": {"raw_businesses", "raw_street_blocks", "raw_addresses"},
    "dim_weather_daily": {"raw_weather_daily"},
    "fct_traffic_crashes": {"raw_traffic_crashes"},
    "fct_sfpd_incidents": {"raw_sfpd_incidents", "raw_traffic_signals"},
    "fct_311_cases": {"raw_311_cases", "raw_addresses"},
    "fct_311_open_backlog": {"raw_311_cases", "raw_addresses"},
    "fct_fire_ems_calls": {"raw_fire_ems_calls"},
    "fct_parking_transactions": {"raw_parking_transactions", "raw_parking_meters"},
    "fct_building_permits": {"raw_building_permits", "raw_addresses"},
    "fct_evictions": {"raw_evictions"},
    "fct_bike_trips": {"raw_bike_trips"},
    "legacy_mart_block_safety_daily": {
        "raw_traffic_crashes",
        "raw_sfpd_incidents",
        "raw_311_cases",
        "raw_fire_ems_calls",
        "raw_weather_daily",
    },
    "legacy_mart_transit_mobility_daily": {
        "raw_bike_trips",
        "raw_parking_transactions",
        "raw_weather_daily",
    },
    "legacy_mart_311_sla_weekly": {"raw_311_cases"},
    "legacy_mart_open_backlog_monthly": {"raw_311_cases", "raw_businesses"},
    "legacy_mart_crashes_enriched": {
        "raw_traffic_crashes",
        "raw_traffic_signals",
        "raw_weather_daily",
        "raw_muni_stops",
    },
    "legacy_mart_permit_conversion": {"raw_building_permits"},
    "exec_city_pulse_weekly": {
        "raw_traffic_crashes",
        "raw_sfpd_incidents",
        "raw_311_cases",
        "raw_fire_ems_calls",
        "raw_bike_trips",
        "raw_parking_transactions",
        "raw_weather_daily",
    },
    "legacy_mart_housing_displacement_monthly": {
        "raw_building_permits",
        "raw_addresses",
        "raw_evictions",
        "raw_businesses",
    },
    "legacy_mart_fire_ems_sla_daily": {
        "raw_fire_ems_calls",
        "raw_weather_daily",
    },
    "legacy_mart_sfpd_precinct_daily": {
        "raw_sfpd_incidents",
        "raw_traffic_signals",
    },
    "legacy_mart_curbside_transit_block_weekly": {
        "raw_parking_transactions",
        "raw_parking_meters",
        "raw_bike_trips",
        "raw_muni_stops",
    },
    "exec_housing_and_economic_pulse_monthly": {
        "raw_building_permits",
        "raw_addresses",
        "raw_evictions",
        "raw_businesses",
        "raw_311_cases",
    },
    "exec_public_safety_sla_weekly": {
        "raw_traffic_crashes",
        "raw_sfpd_incidents",
        "raw_traffic_signals",
        "raw_311_cases",
        "raw_addresses",
        "raw_fire_ems_calls",
        "raw_weather_daily",
    },
}

# Mapping: MetricFlow saved query -> required raw fact & dim tables
SAVED_QUERY_REQUIRED_RAW: dict[str, set[str]] = {
    "sq_block_safety_l1_daily": {
        "raw_street_blocks",
        "raw_bike_network",
        "raw_neighborhoods",
        "raw_police_precincts",
        "raw_traffic_crashes",
        "raw_311_cases",
        "raw_fire_ems_calls",
        "raw_weather_daily",
    },
    "sq_transit_mobility_l1_daily": {
        "raw_street_blocks",
        "raw_neighborhoods",
        "raw_bike_trips",
        "raw_parking_meters",
        "raw_parking_transactions",
        "raw_weather_daily",
    },
    "sq_311_top_service": {"raw_311_cases"},
    "sq_311_top_services": {"raw_311_cases"},
    "sq_311_sla_weekly": {
        "raw_neighborhoods",
        "raw_police_precincts",
        "raw_311_cases",
    },
    "sq_311_open_backlog_monthly": {
        "raw_neighborhoods",
        "raw_311_cases",
    },
    "sq_neighborhood_pulse_l2_monthly": {
        "raw_neighborhoods",
        "raw_traffic_crashes",
        "raw_311_cases",
        "raw_fire_ems_calls",
        "raw_bike_trips",
        "raw_parking_meters",
        "raw_parking_transactions",
        "raw_building_permits",
        "raw_evictions",
    },
    "sq_san_francisco_civic_neighborhood_mobility_and_safety_executive_summary_rollup": {
        "raw_neighborhoods",
        "raw_traffic_crashes",
        "raw_bike_trips",
        "raw_parking_meters",
        "raw_parking_transactions",
    },
    "sq_sfpd_precinct_daily": {
        "raw_sfpd_incidents",
        "raw_police_precincts",
    },
    "sq_conformance_edge_scd2_daily": set(),
    # Upgrade 2: Native MetricFlow Export-Equipped Saved Queries
    "sq_export_block_safety_daily": {
        "raw_street_blocks",
        "raw_bike_network",
        "raw_neighborhoods",
        "raw_police_precincts",
        "raw_traffic_crashes",
        "raw_sfpd_incidents",
        "raw_311_cases",
        "raw_fire_ems_calls",
        "raw_weather_daily",
    },
    "sq_export_transit_mobility_daily": {
        "raw_neighborhoods",
        "raw_bike_trips",
        "raw_parking_meters",
        "raw_parking_transactions",
        "raw_weather_daily",
    },
    "sq_export_311_sla_weekly": {
        "raw_neighborhoods",
        "raw_police_precincts",
        "raw_311_cases",
    },
    "sq_export_open_backlog_monthly": {
        "raw_neighborhoods",
        "raw_311_cases",
    },
    "sq_export_permit_conversion_monthly": {
        "raw_neighborhoods",
        "raw_building_permits",
    },
    "sq_export_neighborhood_pulse_monthly_view": {
        "raw_neighborhoods",
        "raw_traffic_crashes",
        "raw_311_cases",
        "raw_fire_ems_calls",
        "raw_bike_trips",
        "raw_parking_meters",
        "raw_parking_transactions",
        "raw_building_permits",
        "raw_evictions",
    },
    "sq_export_housing_displacement_monthly": {
        "raw_neighborhoods",
        "raw_building_permits",
        "raw_evictions",
        "raw_businesses",
    },
    "sq_export_fire_ems_sla_daily": {
        "raw_neighborhoods",
        "raw_police_precincts",
        "raw_fire_ems_calls",
        "raw_weather_daily",
    },
    "sq_export_sfpd_precinct_daily": {
        "raw_police_precincts",
        "raw_sfpd_incidents",
    },
    "sq_export_curbside_transit_block_weekly": {
        "raw_street_blocks",
        "raw_neighborhoods",
        "raw_parking_meters",
        "raw_parking_transactions",
        "raw_bike_trips",
    },
    # Upgrade 3: Full MetricFlow 0.214.0 Feature Coverage Saved Queries
    "sq_mf_cov_hourly_ebikes_filtered": {
        "raw_neighborhoods",
        "raw_bike_trips",
    },
    "sq_mf_cov_weekly_pulse_filtered": {
        "raw_neighborhoods",
        "raw_traffic_crashes",
        "raw_sfpd_incidents",
        "raw_311_cases",
        "raw_fire_ems_calls",
        "raw_bike_trips",
        "raw_parking_transactions",
        "raw_weather_daily",
    },
    "sq_mf_cov_monthly_businesses_filtered": {
        "raw_neighborhoods",
        "raw_311_cases",
        "raw_businesses",
    },
    "sq_mf_cov_advanced_metrics_filtered": {
        "raw_neighborhoods",
        "raw_fire_ems_calls",
        "raw_311_cases",
        "raw_bike_trips",
        "raw_weather_daily",
    },
}


@dataclass(frozen=True)
class ResolvedSuite:
    name: str
    is_full: bool
    fetch_tables: list[str]
    stub_tables: list[str]
    active_models: list[str]
    dbt_select_args: list[str]
    active_saved_queries: list[str]


def load_manifest() -> dict:
    return yaml.safe_load(MANIFEST_PATH.read_text())


def _register_packs() -> None:
    """Merge manifest `requires` and `packs/*.yml` into the literals above, failing closed on unknown or duplicate names."""
    datasets = load_manifest()["datasets"]
    for table, cfg in datasets.items():
        requires = cfg.get("requires") or []
        unknown = sorted(set(requires) - set(datasets))
        if unknown:
            raise ValueError(f"sources_manifest.yml: {table}.requires names unknown raw source(s) {unknown}")
        if requires:
            TABLE_EXTRA_DEPS[table] = [*TABLE_EXTRA_DEPS.get(table, []), *requires]
    for pack in load_packs():
        for registry, entries in ((MODEL_REQUIRED_RAW, pack.models), (SAVED_QUERY_REQUIRED_RAW, pack.saved_queries)):
            duplicates = sorted(set(entries) & set(registry))
            if duplicates:
                raise ValueError(f"packs/{pack.name}.yml: already registered in suite_registry.py: {duplicates}")
            registry.update({name: set(raws) for name, raws in entries.items()})


_register_packs()


def parse_sources_arg(sources: list[str] | str | None) -> list[str]:
    if not sources:
        return []
    raw_items = [sources] if isinstance(sources, str) else list(sources)
    tokens: list[str] = []
    for item in raw_items:
        for tok in item.split(","):
            tok = tok.strip()
            if tok:
                tokens.append(tok)
    return tokens


def _expand_deps(chosen: set[str]) -> set[str]:
    expanded = set(chosen)
    changed = True
    while changed:
        changed = False
        for t in list(expanded):
            for dep in TABLE_EXTRA_DEPS.get(t, []):
                if dep not in expanded:
                    expanded.add(dep)
                    changed = True
    return expanded


def resolve_suite(suite: str | None = None, sources: list[str] | str | None = None) -> ResolvedSuite:
    manifest = load_manifest()
    all_datasets = list(manifest["datasets"].keys())
    suites = manifest.get("suites", {})
    aliases = manifest.get("source_aliases", {})
    source_tokens = parse_sources_arg(sources)

    if source_tokens:
        chosen: set[str] = set()
        for tok in source_tokens:
            if tok in manifest["datasets"]:
                chosen.add(tok)
            elif tok in aliases:
                chosen.update(aliases[tok])
            elif tok in suites:
                ds = suites[tok]["datasets"]
                chosen.update(all_datasets if ds == "all" else ds)
            else:
                valid = sorted(set(all_datasets) | set(aliases.keys()) | set(suites.keys()))
                raise ValueError(f"Unknown source/alias/suite '{tok}'. Valid options: {', '.join(valid)}")
        expanded = _expand_deps(chosen)
        name = f"custom({','.join(source_tokens)})"
        is_full = len(expanded) == len(all_datasets)
        fetch_tables = [t for t in all_datasets if t in expanded]
    else:
        suite_name = suite or "full"
        if suite_name not in suites:
            raise ValueError(f"Unknown suite '{suite_name}'. Valid suites: {', '.join(suites.keys())}")
        ds = suites[suite_name]["datasets"]
        if ds == "all":
            name = "full"
            is_full = True
            fetch_tables = list(all_datasets)
        else:
            name = suite_name
            expanded = _expand_deps(set(ds))
            is_full = len(expanded) == len(all_datasets)
            fetch_tables = [t for t in all_datasets if t in expanded]

    fetch_set = set(fetch_tables)
    stub_tables = [t for t in all_datasets if t not in fetch_set]

    if is_full:
        active_models = list(MODEL_REQUIRED_RAW.keys())
        dbt_select_args: list[str] = []
    else:
        active_models = [m for m, req in MODEL_REQUIRED_RAW.items() if req.issubset(fetch_set)]
        dbt_select_args = [f"+{m}" for m in active_models]

    active_saved_queries = [sq for sq, req in SAVED_QUERY_REQUIRED_RAW.items() if req.issubset(fetch_set)]

    return ResolvedSuite(
        name=name,
        is_full=is_full,
        fetch_tables=fetch_tables,
        stub_tables=stub_tables,
        active_models=active_models,
        dbt_select_args=dbt_select_args,
        active_saved_queries=active_saved_queries,
    )


def check_manifest_sync(dbt_manifest_path: Path, semantic_manifest_path: Path) -> None:
    """Bidirectionally assert MODEL_REQUIRED_RAW and SAVED_QUERY_REQUIRED_RAW never drift from compiled dbt/MetricFlow DAG."""
    dbt_m = json.loads(dbt_manifest_path.read_text())
    sem_m = json.loads(semantic_manifest_path.read_text())

    nodes = dbt_m.get("nodes", {})
    sources = dbt_m.get("sources", {})
    by_name: dict[str, str] = {}
    compiled_active_models: set[str] = set()
    for uid, node in nodes.items():
        if node.get("package_name") == "sf_civic" and node.get("resource_type") in ("model", "seed"):
            mname = node["name"]
            by_name[mname] = uid
            orig_path = str(node.get("original_file_path", ""))
            if node.get("resource_type") == "seed" or (
                not orig_path.startswith("models/staging/")
                and not orig_path.startswith("models/intermediate/")
            ):
                compiled_active_models.add(mname)

    # Scoped optional enrichment edges ONLY: dim_street_blocks left-joins bike_network and parking_meters,
    # all 9 civic intermediate fact models left-join dim_weather_daily (for trailing weather publisher lag & weather-free suites),
    # and dim_geo_hierarchy unions observed geo tuples from all 11 intermediate spatial-enrichment models
    # (which may be 0-row stubs in light suites).
    optional_enrichment_edges: set[tuple[str, str]] = {
        ("dim_street_blocks", "stg_bike_network"),
        ("dim_street_blocks", "stg_parking_meters"),
        ("int_traffic_crashes", "dim_weather_daily"),
        ("int_sfpd_incidents", "dim_weather_daily"),
        ("int_311_cases", "dim_weather_daily"),
        ("int_311_open_backlog", "dim_weather_daily"),
        ("int_fire_ems_calls", "dim_weather_daily"),
        ("int_parking_transactions", "dim_weather_daily"),
        ("int_building_permits", "dim_weather_daily"),
        ("int_evictions", "dim_weather_daily"),
        ("int_bike_trips", "dim_weather_daily"),
        ("dim_geo_hierarchy", "int_311_cases"),
        ("dim_geo_hierarchy", "int_311_open_backlog"),
        ("dim_geo_hierarchy", "int_traffic_crashes"),
        ("dim_geo_hierarchy", "int_sfpd_incidents"),
        ("dim_geo_hierarchy", "int_fire_ems_calls"),
        ("dim_geo_hierarchy", "int_parking_transactions"),
        ("dim_geo_hierarchy", "int_building_permits"),
        ("dim_geo_hierarchy", "int_evictions"),
        ("dim_geo_hierarchy", "int_bike_trips"),
        ("dim_geo_hierarchy", "int_businesses_scd2"),
        ("dim_geo_hierarchy", "int_muni_stops"),
    }
    pack_geo_int_models = {m for pack in load_packs() for m in pack.geo_intermediate_models}
    optional_enrichment_edges |= {("dim_geo_hierarchy", m) for m in pack_geo_int_models}
    optional_enrichment_edges |= {edge for pack in load_packs() for edge in pack.optional_edges}

    def transitive_raws(uid: str, seen: set[str] | None = None) -> set[str]:
        seen = seen or set()
        if uid in seen:
            return set()
        seen.add(uid)
        out: set[str] = set()
        node = nodes.get(uid) or {}
        parent_name = node.get("name", "")
        for dep in node.get("depends_on", {}).get("nodes", []):
            if dep in sources:
                # The loaders derive this lookup from the selected snapshots, even for sparse suites.
                if sources[dep]["name"] != "_sf_civic_precinct_assignments":
                    out.add(sources[dep]["name"])
            elif dep in nodes:
                child_name = nodes[dep].get("name", "")
                if (parent_name, child_name) in optional_enrichment_edges:
                    continue
                out |= transitive_raws(dep, seen)
        return out

    # 1. Bidirectional model set equality (registered == compiled core/mart/seed models)
    registered_models = set(MODEL_REQUIRED_RAW.keys())
    missing_from_manifest = sorted(registered_models - compiled_active_models)
    if missing_from_manifest:
        raise RuntimeError(
            f"suite_registry drift: registered models missing from compiled dbt manifest: {missing_from_manifest}"
        )
    unregistered_models = sorted(compiled_active_models - registered_models)
    if unregistered_models:
        raise RuntimeError(
            f"suite_registry drift: compiled core/mart/seed models unregistered in MODEL_REQUIRED_RAW: {unregistered_models}"
        )

    # 2. Check every registered model has ALL of its required transitive raw sources satisfied
    #    AND carries NO spurious unnecessary raw dependencies!
    for model_name, req in sorted(MODEL_REQUIRED_RAW.items()):
        uid = by_name[model_name]
        actual_raws = transitive_raws(uid)
        expanded_req = _expand_deps(set(req))
        expanded_actual = _expand_deps(actual_raws)
        missing = actual_raws - expanded_req
        if missing:
            raise RuntimeError(f"suite_registry drift on model '{model_name}': missing raw deps {sorted(missing)}")
        extra = expanded_req - expanded_actual
        if extra:
            raise RuntimeError(f"suite_registry drift on model '{model_name}': spurious unnecessary raw deps {sorted(extra)}")

    # 2b. Explicit dim_geo_hierarchy DAG invariants:
    #     - dim_geo_hierarchy MUST directly depend on all 11 intermediate spatial-enrichment models
    #     - All 9 core facts (+ dim_businesses_scd2, dim_muni_stops) MUST have dim_geo_hierarchy as an ancestor!
    geo_uid = by_name.get("dim_geo_hierarchy")
    if not geo_uid:
        raise RuntimeError("suite_registry drift: dim_geo_hierarchy missing from compiled dbt manifest")
    geo_direct_deps = {
        nodes[d]["name"]
        for d in (nodes[geo_uid].get("depends_on") or {}).get("nodes", [])
        if d in nodes
    }
    expected_geo_int_deps = {
        "int_311_cases",
        "int_311_open_backlog",
        "int_traffic_crashes",
        "int_sfpd_incidents",
        "int_fire_ems_calls",
        "int_parking_transactions",
        "int_building_permits",
        "int_evictions",
        "int_bike_trips",
        "int_businesses_scd2",
        "int_muni_stops",
    } | pack_geo_int_models
    missing_geo_int_deps = sorted(expected_geo_int_deps - geo_direct_deps)
    if missing_geo_int_deps:
        raise RuntimeError(
            f"suite_registry drift: dim_geo_hierarchy missing required intermediate deps {missing_geo_int_deps}"
        )

    def has_ancestor(uid: str, target_uid: str, seen: set[str] | None = None) -> bool:
        seen = seen or set()
        if uid in seen:
            return False
        seen.add(uid)
        for dep in (nodes.get(uid) or {}).get("depends_on", {}).get("nodes", []):
            if dep == target_uid:
                return True
            if dep in nodes and has_ancestor(dep, target_uid, seen):
                return True
        return False

    required_geo_consumers = (
        "fct_traffic_crashes",
        "fct_sfpd_incidents",
        "fct_311_cases",
        "fct_311_open_backlog",
        "fct_fire_ems_calls",
        "fct_parking_transactions",
        "fct_building_permits",
        "fct_evictions",
        "fct_bike_trips",
        "dim_businesses_scd2",
        "dim_muni_stops",
        *(m for pack in load_packs() for m in pack.geo_consumers),
    )
    missing_geo_anc = [m for m in required_geo_consumers if m not in by_name or not has_ancestor(by_name[m], geo_uid)]
    if missing_geo_anc:
        raise RuntimeError(
            f"suite_registry drift: core geo consumers missing dim_geo_hierarchy ancestor in dbt DAG: {missing_geo_anc}"
        )

    # 3. Bidirectional saved-query set equality (registered == compiled semantic_manifest saved queries)
    sem_sqs = sem_m.get("saved_queries", [])
    sem_sq_names = {sq["name"] for sq in sem_sqs}
    registered_sqs = set(SAVED_QUERY_REQUIRED_RAW.keys())
    missing_sq_from_registry = sorted(sem_sq_names - registered_sqs)
    if missing_sq_from_registry:
        raise RuntimeError(f"suite_registry drift: unregistered saved queries {missing_sq_from_registry}")
    missing_sq_from_manifest = sorted(registered_sqs - sem_sq_names)
    if missing_sq_from_manifest:
        raise RuntimeError(
            f"suite_registry drift: registered saved queries missing from semantic_manifest.json: {missing_sq_from_manifest}"
        )

    # 4. Validate EACH saved query's transitive raw dependencies via metrics & group_by entities
    sm_to_dbt: dict[str, str] = {}
    measure_to_sm: dict[str, str] = {}
    entity_to_sm: dict[str, str] = {}
    for sm in sem_m.get("semantic_models", []):
        sm_name = sm["name"]
        dbt_alias = (sm.get("node_relation") or {}).get("alias")
        if dbt_alias:
            sm_to_dbt[sm_name] = dbt_alias
        for ms in sm.get("measures") or []:
            measure_to_sm[ms["name"]] = sm_name
        for ent in sm.get("entities") or []:
            if ent.get("type") in ("primary", "unique", "natural"):
                entity_to_sm[ent["name"]] = sm_name

    metrics_by_name = {m["name"]: m for m in sem_m.get("metrics", [])}

    def _extract_filter_templates(filter_obj: Any) -> list[str]:
        """Extract all where_sql_template strings from both nested filter.where_filters[] and direct filter.where_sql_template."""
        templates: list[str] = []
        if isinstance(filter_obj, dict):
            direct = filter_obj.get("where_sql_template")
            if isinstance(direct, str):
                templates.append(direct)
            wfs = filter_obj.get("where_filters")
            if isinstance(wfs, list):
                for wf in wfs:
                    if isinstance(wf, dict) and isinstance(wf.get("where_sql_template"), str):
                        templates.append(wf["where_sql_template"])
        elif isinstance(filter_obj, list):
            for item in filter_obj:
                templates.extend(_extract_filter_templates(item))
        return templates

    builtin_entities: set[str] = {"metric_time"}
    _MF_CALL_HEAD_RE = re.compile(r"\b(Dimension|TimeDimension|Entity|Metric)\s*\(")

    def _parse_mf_ref_calls(text: str, ctx: str) -> list[tuple[str, str, list[str]]]:
        """Parse every MetricFlow Dimension/TimeDimension/Entity/Metric(...) call supporting BOTH positional
        and keyword-arg (`name=...`, `group_by=[...]`) syntax with arbitrary whitespace, failing closed on malformed calls."""
        calls: list[tuple[str, str, list[str]]] = []
        pos = 0
        n = len(text)
        while pos < n:
            m = _MF_CALL_HEAD_RE.search(text, pos)
            if not m:
                break
            func_name = m.group(1)
            open_paren = m.end() - 1
            depth = 0
            in_quote: str | None = None
            escaped = False
            end_idx = -1
            for i in range(open_paren, n):
                ch = text[i]
                if in_quote is not None:
                    if escaped:
                        escaped = False
                    elif ch == "\\":
                        escaped = True
                    elif ch == in_quote:
                        in_quote = None
                else:
                    if ch in ("'", '"'):
                        in_quote = ch
                    elif ch == "(":
                        depth += 1
                    elif ch == ")":
                        depth -= 1
                        if depth == 0:
                            end_idx = i
                            break
            if end_idx < 0:
                raise RuntimeError(f"suite_registry drift: unterminated {func_name}(...) call in {ctx}: {text!r}")
            call_src = text[m.start() : end_idx + 1]
            try:
                node = ast.parse(call_src, mode="eval").body
            except SyntaxError as exc:
                raise RuntimeError(
                    f"suite_registry drift: unparseable {func_name}(...) call {call_src!r} in {ctx}: {exc}"
                ) from exc
            if not isinstance(node, ast.Call):
                raise RuntimeError(f"suite_registry drift: expected call AST for {call_src!r} in {ctx}")

            ref_name: str | None = None
            if node.args:
                if isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    ref_name = node.args[0].value
            for kw in node.keywords:
                if kw.arg == "name":
                    if isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        ref_name = kw.value.value
            if not ref_name or not ref_name.strip():
                raise RuntimeError(
                    f"suite_registry drift: {func_name}(...) missing string literal name in {ctx}: {call_src!r}"
                )

            extra_gb: list[str] = []
            if func_name == "Metric":
                gb_node = None
                if len(node.args) >= 2:
                    gb_node = node.args[1]
                for kw in node.keywords:
                    if kw.arg == "group_by":
                        gb_node = kw.value
                if isinstance(gb_node, (ast.List, ast.Tuple)):
                    for elt in gb_node.elts:
                        if isinstance(elt, ast.Constant) and isinstance(elt.value, str) and elt.value.strip():
                            extra_gb.append(elt.value.strip())
            elif func_name in ("Dimension", "TimeDimension", "Entity"):
                ep_node = None
                for kw in node.keywords:
                    if kw.arg == "entity_path":
                        ep_node = kw.value
                if isinstance(ep_node, (ast.List, ast.Tuple)):
                    ep_parts = [
                        elt.value.strip()
                        for elt in ep_node.elts
                        if isinstance(elt, ast.Constant) and isinstance(elt.value, str) and elt.value.strip()
                    ]
                    if ep_parts:
                        ref_name = f"{'__'.join(ep_parts)}__{ref_name.strip()}"
            calls.append((func_name, ref_name.strip(), extra_gb))
            pos = end_idx + 1
        return calls

    def _resolve_ref_entity_sms(func_name: str, ref_name: str, ctx: str) -> set[str]:
        """Resolve ALL semantic models along a 1-hop or multi-hop MetricFlow entity/dimension path."""
        parts = [p.strip() for p in ref_name.split("__") if p.strip()]
        if not parts:
            raise RuntimeError(f"suite_registry drift: empty reference '{ref_name}' in {ctx}")
        ent_names = parts if func_name == "Entity" else (parts[:-1] if len(parts) > 1 else parts)
        resolved: set[str] = set()
        for ent in ent_names:
            if ent in entity_to_sm:
                resolved.add(entity_to_sm[ent])
            elif ent not in builtin_entities:
                raise RuntimeError(
                    f"suite_registry drift: unknown entity '{ent}' (from '{ref_name}') in {ctx}"
                )
        return resolved

    def _semantic_models_from_templates(templates: list[str], seen: set[str], ctx: str) -> set[str]:
        out_sms: set[str] = set()
        for tmpl in templates:
            for func_name, ref_name, extra_gb in _parse_mf_ref_calls(tmpl, ctx):
                if func_name in ("Dimension", "TimeDimension", "Entity"):
                    out_sms |= _resolve_ref_entity_sms(func_name, ref_name, ctx)
                elif func_name == "Metric":
                    out_sms |= metric_semantic_models(ref_name, seen, ctx=f"{ctx} filter Metric('{ref_name}')")
                    for gb_item in extra_gb:
                        out_sms |= _resolve_ref_entity_sms("Entity", gb_item, f"{ctx} Metric() group_by")
        return out_sms

    def metric_semantic_models(mname: str, seen: set[str] | None = None, *, ctx: str = "metric") -> set[str]:
        if mname not in metrics_by_name:
            raise RuntimeError(f"suite_registry drift: unresolved metric reference '{mname}' in {ctx}")
        seen = seen if seen is not None else set()
        if mname in seen:
            return set()
        seen.add(mname)
        m = metrics_by_name[mname]
        tp = m.get("type_params") or {}
        out: set[str] = set()
        if tp.get("measure"):
            ms_name = tp["measure"]["name"]
            if ms_name not in measure_to_sm:
                raise RuntimeError(f"suite_registry drift: unresolved measure '{ms_name}' in metric '{mname}'")
            out.add(measure_to_sm[ms_name])
            out |= _semantic_models_from_templates(
                _extract_filter_templates(tp["measure"].get("filter")), seen, f"metric '{mname}' measure"
            )
        for sub in tp.get("metrics") or []:
            out |= metric_semantic_models(sub["name"], seen, ctx=f"metric '{mname}' input")
            out |= _semantic_models_from_templates(
                _extract_filter_templates(sub.get("filter")), seen, f"metric '{mname}' input '{sub['name']}'"
            )
        for side in ("numerator", "denominator"):
            if tp.get(side):
                out |= metric_semantic_models(tp[side]["name"], seen, ctx=f"metric '{mname}' {side}")
                out |= _semantic_models_from_templates(
                    _extract_filter_templates(tp[side].get("filter")), seen, f"metric '{mname}' {side}"
                )
        conv = tp.get("conversion_type_params") or {}
        for side in ("base_measure", "conversion_measure"):
            if conv.get(side):
                ms_name = conv[side]["name"]
                if ms_name not in measure_to_sm:
                    raise RuntimeError(f"suite_registry drift: unresolved measure '{ms_name}' in metric '{mname}' {side}")
                out.add(measure_to_sm[ms_name])
                out |= _semantic_models_from_templates(
                    _extract_filter_templates(conv[side].get("filter")), seen, f"metric '{mname}' {side}"
                )
        # Pick up any entity or metric referenced in metric-level filters (both filter.where_filters[] and filter.where_sql_template)
        out |= _semantic_models_from_templates(
            _extract_filter_templates(m.get("filter")), seen, f"metric '{mname}'"
        )
        return out

    for sq in sem_sqs:
        sq_name = sq["name"]
        qp = sq.get("query_params") or {}
        req_sms: set[str] = set()
        for mname in qp.get("metrics") or []:
            req_sms |= metric_semantic_models(mname, ctx=f"saved_query '{sq_name}'")
        for gb in qp.get("group_by") or []:
            gb_str = str(gb).strip()
            gb_calls = _parse_mf_ref_calls(gb_str, f"saved_query '{sq_name}' group_by")
            if len(gb_calls) != 1 or gb_calls[0][0] not in ("Dimension", "TimeDimension", "Entity"):
                raise RuntimeError(
                    f"suite_registry drift: unparseable group_by expression {gb_str!r} in saved_query '{sq_name}'"
                )
            gb_func, gb_ref, _ = gb_calls[0]
            req_sms |= _resolve_ref_entity_sms(gb_func, gb_ref, f"saved_query '{sq_name}' group_by")
        req_sms |= _semantic_models_from_templates(
            _extract_filter_templates(qp.get("where")), set(), f"saved_query '{sq_name}'"
        )
        actual_sq_raws: set[str] = set()
        for sm_name in req_sms:
            dbt_model = sm_to_dbt.get(sm_name)
            if not dbt_model or dbt_model not in by_name:
                raise RuntimeError(
                    f"suite_registry drift: saved query '{sq_name}' references semantic model '{sm_name}' "
                    f"whose dbt model '{dbt_model}' is missing from dbt manifest"
                )
            actual_sq_raws |= transitive_raws(by_name[dbt_model])
        expanded_sq_req = _expand_deps(set(SAVED_QUERY_REQUIRED_RAW[sq_name]))
        expanded_sq_actual = _expand_deps(actual_sq_raws)
        missing_sq_raws = actual_sq_raws - expanded_sq_req
        if missing_sq_raws:
            raise RuntimeError(
                f"suite_registry drift on saved query '{sq_name}': missing transitive raw deps {sorted(missing_sq_raws)}"
            )
        extra_sq_raws = expanded_sq_req - expanded_sq_actual
        if extra_sq_raws:
            raise RuntimeError(
                f"suite_registry drift on saved query '{sq_name}': spurious unnecessary raw deps {sorted(extra_sq_raws)}"
            )

    print(f"[suite_registry] manifest sync OK ({len(MODEL_REQUIRED_RAW)} models, {len(sem_sq_names)} saved queries)")


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect or resolve sf_civic test suites & individual sources")
    parser.add_argument("--list", action="store_true", help="List available suites and short source aliases")
    parser.add_argument("--suite", default=None, help="Named suite (muni, baywheels, transit, safety, housing, full)")
    parser.add_argument("--sources", nargs="*", default=None, help="Individual raw_* tables or short aliases")
    parser.add_argument("--json", action="store_true", help="Output resolved suite as JSON")
    parser.add_argument(
        "--check-manifest",
        nargs="+",
        metavar="MANIFEST",
        default=None,
        help="Check manifest sync: pass (DBT_MANIFEST SEMANTIC_MANIFEST) or a single semantic_manifest.json path",
    )
    args = parser.parse_args()

    if args.check_manifest:
        if len(args.check_manifest) == 1:
            sem_p = Path(args.check_manifest[0])
            dbt_p = sem_p.parent / "manifest.json"
        elif len(args.check_manifest) == 2:
            dbt_p, sem_p = Path(args.check_manifest[0]), Path(args.check_manifest[1])
        else:
            raise SystemExit("--check-manifest expects 1 (semantic_manifest.json) or 2 (manifest.json semantic_manifest.json) paths")
        check_manifest_sync(dbt_p, sem_p)
        return 0

    manifest = load_manifest()
    if args.list:
        print("=== Named Suites (--suite <name>) ===")
        for sname, scfg in manifest.get("suites", {}).items():
            resolved = resolve_suite(sname, None)
            print(f"  {sname:12s} ({len(resolved.fetch_tables):2d} sources) - {scfg['description']}")
        print("\n=== Individual Source Aliases (--sources <a,b,...>) ===")
        for alias, targets in manifest.get("source_aliases", {}).items():
            print(f"  {alias:16s} -> {', '.join(targets)}")
        return 0

    resolved = resolve_suite(args.suite, args.sources)
    if args.json:
        print(
            json.dumps(
                {
                    "name": resolved.name,
                    "is_full": resolved.is_full,
                    "fetch_tables": resolved.fetch_tables,
                    "stub_tables": resolved.stub_tables,
                    "active_models": resolved.active_models,
                    "dbt_select_args": resolved.dbt_select_args,
                    "active_saved_queries": resolved.active_saved_queries,
                },
                indent=2,
            )
        )
    else:
        print(f"Suite: {resolved.name} (full={resolved.is_full})")
        print(f"  Fetch tables ({len(resolved.fetch_tables)}): {', '.join(resolved.fetch_tables)}")
        print(f"  0-row stubs  ({len(resolved.stub_tables)}): {', '.join(resolved.stub_tables) or '(none)'}")
        print(f"  Active models ({len(resolved.active_models)}): {', '.join(resolved.active_models)}")
        print(f"  Saved queries ({len(resolved.active_saved_queries)}): {', '.join(resolved.active_saved_queries) or '(none)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
