#!/usr/bin/env python3
"""Fetch real San Francisco civic & mobility datasets into local Parquet files.

Reads `sources_manifest.yml`, fetches DataSF, NOAA NCEI (SFO local standard time),
BART, USGS and Bay Wheels files, strips personal fields, extracts flat lat/lon
coordinates from GeoJSON shapes, validates staged Parquets before publication, and atomically
writes Arrow/Parquet files and `_fetch_receipt.json`.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Iterator
import concurrent.futures
import csv
from datetime import date, datetime, timedelta, timezone
import fcntl
from functools import lru_cache
import hashlib
import io
import json
import os
import re
import shutil
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path
from typing import Any, Callable

import duckdb
import httpx
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from socrata_snapshot import PublicationChanged, SocrataSnapshot
from source_coverage import (
    LOCAL_TZ,
    bart_file_periods,
    build_source_coverage_report,
    empty_allowed,
    format_coverage_table,
    resolve_date_window,
    write_source_coverage_parquet,
)
from suite_registry import parse_sources_arg, resolve_suite

ROOT_DIR = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT_DIR / "sources_manifest.yml"
ACQUISITION_QUERY_VERSION = "v3"
DEFAULT_RUNAWAY_ROW_CAP = 2_000_000
_SHA256_HEX_RE = re.compile(r"[0-9a-f]{64}")
DEFAULT_HTTP_ATTEMPTS = 5
DEFAULT_HTTP_TIMEOUT = httpx.Timeout(connect=30.0, read=120.0, write=30.0, pool=30.0)
SHORT_HTTP_TIMEOUT = httpx.Timeout(connect=30.0, read=30.0, write=30.0, pool=30.0)


def _is_allowable_unpublished_month(ym_token: str, today: date | None = None) -> bool:
    """Return True STRICTLY ONLY if `ym_token` (`YYYYMM` or `YYYY-MM`) is the exact current
    calendar month `(today.year, today.month)` (never previous or future months)."""
    t = today or datetime.now(LOCAL_TZ).date()
    clean = ym_token.replace("-", "")
    if len(clean) != 6 or not clean.isdigit():
        return False
    y, m = int(clean[:4]), int(clean[4:6])
    if not (1 <= m <= 12):
        return False
    return (y, m) == (t.year, t.month)

# Explicit column allowlists per DataSF dataset (ensures clean flat schemas & zero PII)
SOCRATA_COLUMNS: dict[str, list[str]] = {
    "raw_street_blocks": [
        "cnn", "streetname", "street", "st_type", "f_node_cnn", "t_node_cnn",
        "f_st", "t_st", "classcode", "oneway", "lf_fadd", "lf_toadd", "rt_fadd", "rt_toadd",
        "nhood", "analysis_neighborhood", "supervisor_district", "zip_code",
        "accepted", "active", "layer", "line",
    ],
    "raw_traffic_signals": [
        "objectid", "cnn", "analysis_neighborhood", "aps", "ped_signal", "ped_actuat",
        "caltrans", "ic_make", "model",
    ],
    "raw_addresses": [
        "eas_address_id", "eas_baseid", "address", "address_number",
        "street_name", "street_type", "street_full_street_name", "cnn",
        "parcel_number", "nhood", "supdistpad", "zip_code", "latitude", "longitude",
    ],
    "raw_neighborhoods": ["nhood", "sum_acres", "sum_sqmi"],
    # Explicitly omits `supname` (personal supervisor display name) for zero-PII hygiene
    "raw_supervisor_districts": ["supdist", "supdistpad", "supervisor"],
    "raw_police_precincts": ["district", "company", "shape_area"],
    "raw_bike_network": [
        "objectid", "cnn", "streetname", "from_st", "to_st", "facility_t",
        "buffered", "raised", "greenwave", "sharrow", "contraflow", "double",
        "length", "install_yr", "symbology",
    ],
    "raw_muni_stops": [
        "objectid", "stopid", "stopname", "onstreet", "atstreet",
        "latitude", "longitude", "supervisor_district",
        "serviceplanningstoptype", "accessibilitymask", "orientation",
    ],
    "raw_muni_routes": [
        "objectid", "route_name", "lineabbr", "direction",
        "patternid", "pattern", "pattern_type", "sub_type",
    ],
    "raw_parking_meters": [
        "objectid", "post_id", "street_seg_ctrln_id", "street_name", "street_num",
        "analysis_neighborhood", "supervisor_district", "cap_color",
        "meter_type", "meter_vendor", "active_meter_flag",
        "on_offstreet_type", "pm_district_id", "latitude", "longitude",
    ],
    # Explicitly omits `ownership_name`, `mailing_address_1`, and `dba_name` (zero-PII hygiene);
    # includes non-PII neighborhood/district/location
    "raw_businesses": [
        "uniqueid", "certificate_number", "ttxid",
        "full_business_address", "city", "state", "business_zip",
        "neighborhoods_analysis_boundaries", "supervisor_district", "location",
        "dba_start_date", "dba_end_date", "location_start_date", "location_end_date",
        "self_reported_naics_code", "parking_tax", "transient_occupancy_tax",
        "administratively_closed",
    ],
    "raw_traffic_crashes": [
        "unique_id", "case_id_pkey", "cnn_intrsctn_fkey", "collision_datetime", "collision_date",
        "collision_time", "collision_severity", "number_injured", "number_killed",
        "type_of_collision", "dph_col_grp", "dph_col_grp_description",
        "party1_type", "party2_type", "party_at_fault", "ped_action",
        "lighting", "weather_1", "road_surface", "control_device",
        "primary_rd", "secondary_rd", "intersection",
        "analysis_neighborhood", "police_district", "supervisor_district",
        "tb_latitude", "tb_longitude", "data_updated_at",
    ],
    "raw_sfpd_incidents": [
        "row_id", "incident_id", "incident_number", "incident_datetime", "incident_date",
        "report_datetime", "incident_category", "incident_subcategory", "incident_description",
        "resolution", "report_type_code", "filed_online", "cnn", "intersection",
        "analysis_neighborhood", "police_district", "supervisor_district",
        "latitude", "longitude",
    ],
    "raw_311_cases": [
        "service_request_id", "requested_datetime", "closed_date", "updated_datetime",
        "status_description", "agency_responsible", "service_name", "service_subtype",
        "service_details", "address", "street", "analysis_neighborhood",
        "police_district", "supervisor_district", "source", "lat", "long",
    ],
    "raw_fire_ems_calls": [
        "rowid", "call_number", "incident_number", "unit_id", "unit_type",
        "call_type", "call_type_group", "priority", "final_priority",
        "call_date", "received_dttm", "entry_dttm", "dispatch_dttm",
        "response_dttm", "on_scene_dttm", "transport_dttm", "hospital_dttm", "available_dttm",
        "address", "battalion", "station_area", "neighborhoods_analysis_boundaries",
        "supervisor_district", "zipcode_of_incident", "als_unit", "number_of_alarms",
        "case_location",
    ],
    "raw_parking_transactions": [
        "transmission_datetime", "post_id", "street_block", "payment_type",
        "meter_event_type", "session_start_dt", "session_end_dt", "gross_paid_amt",
    ],
    "raw_building_permits": [
        "record_id", "permit_number", "permit_type", "permit_type_definition",
        "status", "status_date", "filed_date", "approved_date", "issued_date",
        "last_permit_activity_date", "estimated_cost", "revised_cost",
        "existing_use", "proposed_use", "existing_units", "proposed_units", "adu",
        "street_number", "street_name", "street_suffix", "block", "lot",
        "neighborhoods_analysis_boundaries", "supervisor_district", "zipcode",
        "location",
    ],
    "raw_evictions": [
        "eviction_id", "address", "city", "state", "zip", "file_date",
        "non_payment", "breach", "nuisance", "illegal_use", "failure_to_sign_renewal",
        "access_denial", "unapproved_subtenant", "owner_move_in", "demolition",
        "capital_improvement", "substantial_rehab", "ellis_act_withdrawal",
        "condo_conversion", "neighborhood", "supervisor_district", "client_location",
    ],
}

GEO_POINT_TABLES: dict[str, str] = {
    "raw_businesses": "location",
    "raw_fire_ems_calls": "case_location",
    "raw_building_permits": "location",
    "raw_evictions": "client_location",
}


@lru_cache(maxsize=1)
def _manifest_datasets() -> dict[str, dict[str, Any]]:
    return yaml.safe_load(MANIFEST_PATH.read_text())["datasets"]


def _declared_schema_columns(cfg: dict[str, Any]) -> list[str]:
    """Raw column names of a source that declares `columns`, with its `geo_point` flattened in place."""
    geo_point = cfg.get("geo_point")
    if geo_point and geo_point not in cfg["columns"]:
        raise ValueError(f"geo_point {geo_point!r} must be listed in columns")
    cols: list[str] = []
    for col in cfg["columns"]:
        cols += ["latitude", "longitude"] if col == geo_point else [col]
    if len(set(cols)) != len(cols):
        raise ValueError(f"Duplicate raw column names: {cols}")
    return cols


def uses_date_window(cfg: dict[str, Any]) -> bool:
    """Annual and snapshot sources use preset predicates. All dated feeds use the resolved window."""
    return cfg.get("cadence") in {"daily", "hourly", "monthly", "sparse"}


def window_start(cfg: dict[str, Any], start_date: str) -> str:
    """First date a windowed row may carry; a monthly row is dated the 1st but covers its whole month."""
    return f"{start_date[:7]}-01" if cfg.get("cadence") == "monthly" else start_date


# Keep ordinal streets (e.g. 3RD ST), never a second number or other unparsed address fragment.
STREET_ONLY = r"(?:[0-9]{1,2}(?:ST|ND|RD|TH) )?[A-Z .'-]+"


def socrata_select(cfg: dict[str, Any]) -> dict[str, str]:
    """Ask the publisher for block-level fields only, even when the input includes a direction."""
    select = dict(cfg.get("select") or {})
    if block := cfg.get("street_block"):
        col, start = block["column"], block["start"]
        cases: dict[str, list[str]] = {"block_start": [], "street_side": [], "street_name": []}
        digits = []
        # SoQL's CASE takes predicate/value pairs. Unmatched intersections and lots stay null.
        for length in range(1, 5):
            last = f"substring({col},{start + length - 1},1)"
            digits.append(f"{last} between '0' and '9'")
            match = " and ".join([*digits, f"substring({col},{start + length},1)=' '"])
            hundred = "'0'" if length < 3 else f"substring({col},{start},{length - 2})||'00'"
            cases["block_start"].append(f"{match},{hundred}")
            cases["street_side"].append(f"{match},case({last} in ('1','3','5','7','9'),'odd',true,'even')")
            cases["street_name"].append(f"{match},trim(substring({col},{start + length + 1},60))")
        select.update({key: f"case({','.join(values)})" for key, values in cases.items()})
    return select


def check_forbidden_columns(name: str, cfg: dict[str, Any]) -> None:
    """Refuse a source whose request would return a column listed in `forbidden_columns`."""
    select = socrata_select(cfg)
    requested = [*cfg.get("columns", []), *(cfg.get("group_by") or []), *select, *select.values()]
    # Words inside string literals are not column references
    words = {w for expr in requested for w in re.findall(r"\w+", re.sub(r"'(?:[^']|'')*'", "", expr).lower())}
    hits = sorted(words & {c.lower() for c in cfg.get("forbidden_columns") or []})
    if hits:
        raise RuntimeError(f"{name} requests forbidden column(s): {', '.join(hits)}")


def get_raw_schema_columns(table_name: str) -> list[str]:
    """Single source of truth for raw Parquet & warehouse column names (used by fetchers & 0-row stubs)."""
    cfg = _manifest_datasets().get(table_name) or {}
    if "columns" in cfg:
        return _declared_schema_columns(cfg)
    if table_name == "raw_weather_daily":
        return [
            "weather_date", "temp_max_c", "temp_min_c",
            "precipitation_mm", "wind_speed_max_kmh", "cloud_cover_mean_pct",
        ]
    if table_name == "raw_bike_trips":
        return [
            "ride_id", "rideable_type", "started_at", "ended_at",
            "start_station_name", "start_station_id", "end_station_name", "end_station_id",
            "start_lat", "start_lng", "end_lat", "end_lng", "member_casual",
        ]
    raw_cols = SOCRATA_COLUMNS[table_name]
    drop_geo = set(GEO_POINT_TABLES.values()) | {"line"}
    final_cols = [c for c in raw_cols if c not in drop_geo]
    if table_name == "raw_street_blocks":
        final_cols += ["mid_lat", "mid_lon", "from_lat", "from_lon", "to_lat", "to_lon"]
    elif table_name in GEO_POINT_TABLES:
        final_cols += ["latitude", "longitude"]
    return final_cols


def http_get_with_retry(
    client: httpx.Client,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    timeout: httpx.Timeout | float = DEFAULT_HTTP_TIMEOUT,
    max_attempts: int = DEFAULT_HTTP_ATTEMPTS,
) -> httpx.Response:
    """Retry transient network errors, 428/429 rate limits (honoring Retry-After), 5xx, and Socrata responses
    served from an out-of-date copy; fail fast on 4xx."""
    last_exc: Exception | None = None
    for attempt in range(max_attempts):
        try:
            resp = client.get(url, params=params, timeout=timeout)
            if resp.status_code in (428, 429) or resp.status_code >= 500:
                if attempt + 1 == max_attempts:
                    resp.raise_for_status()
                retry_after = resp.headers.get("Retry-After")
                delay = float(retry_after) if (retry_after and retry_after.isdigit()) else (2.0 * (2 ** attempt))
                time.sleep(min(delay, 30.0))
                continue
            resp.raise_for_status()
            # Socrata answers some queries from a copy that can be a week old, still with HTTP 200
            if resp.headers.get("X-SODA2-Data-Out-Of-Date", "").lower() != "true":
                return resp
            last_exc = RuntimeError("server kept answering from an out-of-date copy")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code < 500 and exc.response.status_code not in (428, 429):
                raise
            last_exc = exc
        except (httpx.TransportError, httpx.TimeoutException) as exc:
            last_exc = exc
        if attempt + 1 < max_attempts:
            time.sleep(min(2.0 * (2 ** attempt), 30.0))
    raise RuntimeError(f"GET {url} failed after {max_attempts} attempts: {last_exc}")


def extract_geo_coords(row: dict[str, Any], table_name: str, geo_point: str | None = None) -> None:
    """Flatten nested GeoJSON Point/LineString fields into scalar lat/lon columns."""
    if table_name == "raw_street_blocks":
        line = row.pop("line", None)
        mid_lat = mid_lon = f_lat = f_lon = t_lat = t_lon = None
        if isinstance(line, dict):
            coords = line.get("coordinates") or []
            if coords and isinstance(coords[0], list) and coords[0] and isinstance(coords[0][0], list):
                pts = [pt for seg in coords for pt in seg]
            else:
                pts = coords
            if pts:
                f_lon, f_lat = float(pts[0][0]), float(pts[0][1])
                t_lon, t_lat = float(pts[-1][0]), float(pts[-1][1])
                # Interpolate halfway along cumulative polyline length (gives exact segment midpoint for 2-pt blocks)
                if len(pts) == 1:
                    mid_lon, mid_lat = f_lon, f_lat
                else:
                    seg_lens = [
                        ((float(pts[i + 1][0]) - float(pts[i][0])) ** 2 + (float(pts[i + 1][1]) - float(pts[i][1])) ** 2) ** 0.5
                        for i in range(len(pts) - 1)
                    ]
                    total_len = sum(seg_lens)
                    if total_len <= 0.0:
                        mid_lon, mid_lat = 0.5 * (f_lon + t_lon), 0.5 * (f_lat + t_lat)
                    else:
                        half = 0.5 * total_len
                        acc = 0.0
                        mid_lon, mid_lat = 0.5 * (f_lon + t_lon), 0.5 * (f_lat + t_lat)
                        for i, slen in enumerate(seg_lens):
                            if acc + slen >= half and slen > 0.0:
                                frac = (half - acc) / slen
                                x0, y0 = float(pts[i][0]), float(pts[i][1])
                                x1, y1 = float(pts[i + 1][0]), float(pts[i + 1][1])
                                mid_lon = x0 + frac * (x1 - x0)
                                mid_lat = y0 + frac * (y1 - y0)
                                break
                            acc += slen
        row["mid_lat"] = None if mid_lat is None else str(mid_lat)
        row["mid_lon"] = None if mid_lon is None else str(mid_lon)
        row["from_lat"] = None if f_lat is None else str(f_lat)
        row["from_lon"] = None if f_lon is None else str(f_lon)
        row["to_lat"] = None if t_lat is None else str(t_lat)
        row["to_lon"] = None if t_lon is None else str(t_lon)
    elif geo_key := geo_point or GEO_POINT_TABLES.get(table_name):
        pt = row.pop(geo_key, None)
        lat = lon = None
        if isinstance(pt, dict):
            if "coordinates" in pt and isinstance(pt["coordinates"], list) and len(pt["coordinates"]) >= 2:
                lon, lat = float(pt["coordinates"][0]), float(pt["coordinates"][1])
            elif "latitude" in pt and "longitude" in pt:
                lat, lon = float(pt["latitude"]), float(pt["longitude"])
        row["latitude"] = None if lat is None else str(lat)
        row["longitude"] = None if lon is None else str(lon)


def rows_to_parquet(
    rows: list[dict[str, Any]], columns: list[str], out_path: Path, *, allow_empty: bool = False
) -> int:
    """Atomically write uniform string-typed raw Parquet (preserving exact raw fidelity before dbt typing).

    Writes to a sibling temp file, validates schema and row count (0 rows only with `allow_empty`), and only
    then atomically replaces `out_path` via `os.replace()`. Never unlinks an existing valid file on failure.
    """
    if not rows and not allow_empty:
        raise RuntimeError(f"Refusing to write 0-row Parquet for {out_path.stem}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    arrays = {}
    for col in columns:
        vals = []
        for r in rows:
            v = r.get(col)
            if v is None:
                vals.append(None)
            elif isinstance(v, (dict, list)):
                vals.append(json.dumps(v, separators=(",", ":")))
            else:
                vals.append(str(v))
        arrays[col] = pa.array(vals, type=pa.string())
    table = pa.table(arrays)
    tmp_path = out_path.with_name(f"{out_path.name}.tmp.{os.getpid()}")
    try:
        pq.write_table(table, tmp_path, compression="zstd")
        written_schema = pq.read_schema(tmp_path)
        if written_schema.names != columns:
            raise RuntimeError(f"Written temp Parquet schema mismatch for {out_path.stem}: {written_schema.names} != {columns}")
        written_rows = pq.read_metadata(tmp_path).num_rows
        if written_rows != len(rows):
            raise RuntimeError(f"Written temp Parquet row-count mismatch for {out_path.stem}: {written_rows} != {len(rows)}")
        os.replace(tmp_path, out_path)
    except BaseException:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise
    return len(rows)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _schema_sha256(cols: list[str]) -> str:
    return hashlib.sha256("\n".join(cols).encode("utf-8")).hexdigest()


# Kinds built from downloaded files. Their receipt entry keeps the digest of each file under `source_files`.
SOURCE_FILE_KINDS = ("bart_od", "bart_stations", "ca_sov")


def has_source_file_digests(cfg: dict[str, Any], meta: dict[str, Any]) -> bool:
    """True unless a source built from downloaded files lacks a valid digest of them."""
    if cfg["kind"] not in SOURCE_FILE_KINDS:
        return True
    files = meta.get("source_files")
    if not isinstance(files, dict) or not files:
        return False
    start, end = meta.get("start_date"), meta.get("end_date")
    if cfg["kind"] == "bart_stations":
        if set(files) != {"bart_gtfs.zip"}:
            return False
    elif cfg["kind"] == "bart_od":
        if not start or not end:
            return False
        periods = bart_file_periods(cfg["fetch"]["file_patterns"], date.fromisoformat(start), date.fromisoformat(end))
        pending: list[str] = []
        seen = set()
        for first, _, names in periods:
            matches = set(names).intersection(files)
            if not matches and len(names) > 1:
                pending.append(first.isoformat())
            elif pending or len(matches) != 1:
                return False
            seen.update(matches)
        if seen != files.keys() or pending != meta.get("unpublished_months", []):
            return False
    elif cfg["kind"] == "ca_sov":
        from ca_sov import workbook_key

        expected = [workbook_key(b["url"]) for e in cfg["fetch"]["elections"] for b in e["workbooks"]]
        if len(files) != len(expected) or files.keys() != set(expected):
            return False
    return all(isinstance(sha, str) and _SHA256_HEX_RE.fullmatch(sha) for sha in files.values())


def check_bart_archives(datasets: dict[str, Any], entries: dict[str, Any], names: Iterable[str]) -> None:
    """The two projections of the OD archive must describe the same edition."""
    files = [entries.get(n, {}).get("source_files") for n in names if datasets[n]["kind"] == "bart_od"]
    if len(files) > 1 and (not files[0] or any(f != files[0] for f in files)):
        raise RuntimeError("The BART OD and station products must use identical source archives")


def stale_custom_window_reason(
    name: str,
    cfg: dict[str, Any],
    path: Path,
    meta: dict[str, Any],
    start_date: str,
    end_date: str,
    *,
    today: date | None = None,
) -> str | None:
    """Say what the publisher should have added since this custom window was cached, or None."""
    from verify_snapshot import _check_weather_measurement_completeness

    today = today or datetime.now(LOCAL_TZ).date()
    if cfg["kind"] == "bart_od" and meta.get("unpublished_months"):
        return "BART monthly archives were not yet published"
    if name == "raw_earthquakes":
        # A USGS pull during the last local day cannot establish that the day
        # was quiet. Refresh it online once that day has finished.
        fetched = meta.get("fetched_at_utc")
        if not fetched or datetime.fromisoformat(fetched).astimezone(LOCAL_TZ).date() <= date.fromisoformat(end_date):
            return "USGS observations did not cover the entire last day"
    if name == "raw_weather_daily":
        try:
            with duckdb.connect(":memory:") as con:
                _check_weather_measurement_completeness(
                    con, path, start_date, end_date, is_custom_window=True, today=today
                )
        except RuntimeError as exc:
            return str(exc)
    due = [d for d in meta.get("unpublished_days") or [] if (today - date.fromisoformat(d)).days >= cfg["lag_tolerance_days"]]
    return f"daily files for {', '.join(due)} should be published by now" if due else None


def build_table_fingerprint(
    name: str,
    cfg: dict[str, Any],
    preset_name: str,
    preset_cfg: dict[str, Any],
) -> dict[str, Any]:
    """Canonical acquisition provenance fingerprint for a raw table (shared with verify_snapshot.py)."""
    cat = cfg.get("category")
    kind = cfg.get("kind")
    declared = "columns" in cfg
    sub = (
        _subsample_clause(name, cfg["date_column"], preset_name)
        if cat == "fact" and kind == "socrata" and not declared
        else None
    )
    fp: dict[str, Any] = {
        "preset": preset_name,
        "start_date": preset_cfg["start_date"],
        "end_date": preset_cfg["end_date"],
        "subsample": sub,
        "kind": kind,
        "source_url": cfg.get("url") or cfg.get("bucket_url"),
        "dataset_id": cfg.get("dataset_id"),
        "date_column": cfg.get("date_column"),
        "query_version": ACQUISITION_QUERY_VERSION,
    }
    if kind == "noaa_ncei":
        fp["station_id"] = cfg["station_id"]
    if name == "raw_street_blocks":
        fp["geom_version"] = "v2_polyline_midpoint"
    if name == "raw_311_cases":
        fp["carryin_days"] = 365
    if name in ("raw_addresses", "raw_businesses"):
        fp["uncapped"] = True
    if kind == "baywheels_s3":
        fp["baywheels_months"] = preset_cfg["baywheels_months"]
        fp["max_bike_rows_per_month"] = preset_cfg["max_bike_rows_per_month"]
    elif cat == "fact":
        fp["max_rows"] = int(preset_cfg.get("max_rows_per_fact", DEFAULT_RUNAWAY_ROW_CAP))
    if declared:
        # Every key is present even when unset, so removing a manifest field also invalidates the receipt.
        # The JSON round trip gives the values the form they have when read back from the receipt.
        fp |= json.loads(json.dumps({
            "select": socrata_select(cfg) or None,
            "group_by": cfg.get("group_by"),
            "where": cfg.get("where"),
            "preset_where": _preset_predicate(name, cfg, preset_name),
            "window_start": (
                window_start(cfg, preset_cfg["start_date"]) if uses_date_window(cfg) else None
            ),
            "geo_point": cfg.get("geo_point"),
            "fetch": cfg.get("fetch"),
        }))
    fp["schema_sha256"] = _schema_sha256(_declared_schema_columns(cfg) if declared else get_raw_schema_columns(name))
    return fp


def _preset_predicate(name: str, cfg: dict[str, Any], preset_name: str) -> str | None:
    """The `preset_where` rule of the `--preset` in use, which also applies under a custom date window."""
    rules = cfg.get("preset_where")
    if not rules:
        return None
    if preset_name not in rules:
        raise RuntimeError(f"{name} has no preset_where rule for preset={preset_name}")
    return rules[preset_name]


def _subsample_clause(name: str, dt_col: str, preset_name: str) -> str | None:
    """Deterministic minute/second samples on every day. Predicates nest on overlapping dates."""
    if preset_name in ("dev", "recent"):
        return {
            "raw_311_cases": f"date_extract_mm({dt_col}) < 8",
            "raw_fire_ems_calls": f"date_extract_mm({dt_col}) < 15",
            "raw_parking_transactions": (
                f"date_extract_mm({dt_col}) = 17 "
                f"AND date_extract_ss({dt_col}) >= 1 AND date_extract_ss({dt_col}) <= 15"
            ),
        }.get(name)
    if preset_name == "medium":
        return {
            "raw_311_cases": f"date_extract_mm({dt_col}) < 16",
            "raw_fire_ems_calls": f"date_extract_mm({dt_col}) < 30",
            "raw_parking_transactions": (
                f"date_extract_mm({dt_col}) IN (17, 47) "
                f"AND date_extract_ss({dt_col}) >= 1 AND date_extract_ss({dt_col}) <= 15"
            ),
        }.get(name)
    if preset_name in ("full", "full_through_2026"):
        return {
            "raw_311_cases": f"date_extract_mm({dt_col}) < 32",
            "raw_parking_transactions": (
                f"date_extract_mm({dt_col}) IN (7, 17, 27, 37, 47, 57) "
                f"AND date_extract_ss({dt_col}) >= 1 AND date_extract_ss({dt_col}) <= 15"
            ),
        }.get(name)
    return None


def _date_spans(start: str, stop: str, *, monthly: bool) -> Iterator[tuple[str, str]]:
    """Partition a half-open range without duplicating month boundaries or widening short windows."""
    while start < stop:
        upper = stop
        if monthly:
            day = date.fromisoformat(start)
            next_month = (day.replace(day=1) + timedelta(days=31)).replace(day=1)
            upper = min(stop, next_month.isoformat())
        yield start, upper
        start = upper


def fetch_socrata_table(
    client: httpx.Client,
    name: str,
    cfg: dict[str, Any],
    preset_name: str,
    preset_cfg: dict[str, Any],
    out_path: Path,
    *,
    is_custom_window: bool,
) -> tuple[str, int, float, bool, dict[str, Any]]:
    t0 = time.monotonic()
    base_url = cfg["url"]
    cat = cfg["category"]
    declared = "columns" in cfg
    raw_cols = cfg["columns"] if declared else SOCRATA_COLUMNS[name]
    select = socrata_select(cfg)
    if unknown := sorted(set(select) - set(raw_cols)):
        raise ValueError(f"{name} select keys missing from columns: {', '.join(unknown)}")
    group_by = cfg.get("group_by") or []
    if ungrouped := sorted(set(group_by) - set(raw_cols)):
        raise ValueError(f"{name} group_by columns missing from columns: {', '.join(ungrouped)}")
    monthly = cfg.get("split_by_month", False)
    page_size = 50000 if declared or monthly or name in ("raw_addresses", "raw_businesses") else 10000
    max_rows = (
        int(preset_cfg.get("max_rows_per_fact", DEFAULT_RUNAWAY_ROW_CAP))
        if cat == "fact"
        else DEFAULT_RUNAWAY_ROW_CAP
    )

    select_expr = ",".join(f"{select[c]} AS {c}" if c in select else c for c in raw_cols)
    truncated = False
    pk = cfg.get("primary_key")
    pk_cols = [pk] if isinstance(pk, str) else (pk or [])
    snapshot = SocrataSnapshot(name)

    def get_same_version(params: dict[str, Any]) -> httpx.Response:
        resp = http_get_with_retry(client, base_url, params=params, timeout=DEFAULT_HTTP_TIMEOUT)
        snapshot.observe(resp.headers.get("Last-Modified"))
        return resp

    def query_upstream_count(where_clause: str | None) -> int:
        if group_by:
            groups = ",".join(f"{select[c]} AS {c}" if c in select else c for c in group_by)
            where_part = f" WHERE {where_clause}" if where_clause else ""
            params: dict[str, Any] = {
                "$query": f"SELECT {groups}{where_part} GROUP BY {','.join(group_by)} |> SELECT count(*) AS cnt"
            }
        else:
            params = {"$select": "count(*) AS cnt"}
            if where_clause:
                params["$where"] = where_clause
        resp = get_same_version(params)
        payload = resp.json()
        if not isinstance(payload, list) or not payload or not isinstance(payload[0], dict):
            raise RuntimeError(f"Socrata count(*) returned malformed payload for {name}: {payload!r}")
        raw_cnt = payload[0].get("cnt")
        if raw_cnt is None:
            # Fallback to standard Socrata auto-alias (`count` or `count_1`) if server ignored `AS cnt`
            for k, v in payload[0].items():
                if "count" in str(k).lower():
                    raw_cnt = v
                    break
        if raw_cnt is None:
            raise RuntimeError(f"Socrata count(*) missing count field for {name}: {payload[0]!r}")
        cnt = int(str(raw_cnt).strip())
        if cnt < 0:
            raise RuntimeError(f"Socrata count(*) returned {cnt} eligible rows for {name} (preset={preset_name})")
        return cnt

    def fetch_window(where_clause: str | None, order_expr: str, window_cap: int | None) -> list[dict[str, Any]]:
        nonlocal truncated
        expected_upstream_count = query_upstream_count(where_clause)
        w_rows: list[dict[str, Any]] = []
        seen_page_hashes: set[str] = set()
        seen_pks: set[str] = set()
        offset = 0
        while window_cap is None or len(w_rows) < window_cap:
            limit = page_size if window_cap is None else min(page_size, window_cap - len(w_rows))
            params: dict[str, Any] = {
                "$select": select_expr,
                "$limit": limit,
                "$offset": offset,
                "$order": order_expr,
            }
            if where_clause:
                params["$where"] = where_clause
            if group_by:
                params["$group"] = ",".join(group_by)
            resp = get_same_version(params)
            batch = resp.json()
            if not batch:
                break
            # Detect repeated identical Socrata pages immediately (prevents silent revenue/row doubling!)
            page_hash = hashlib.sha256(
                json.dumps(batch, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()
            if page_hash in seen_page_hashes:
                raise RuntimeError(
                    f"Socrata pagination returned a repeated identical page on {name} at offset={offset} "
                    f"(len={len(batch)}); aborting to prevent duplicate corruption"
                )
            seen_page_hashes.add(page_hash)
            if pk_cols:
                for r in batch:
                    pk_vals = [r.get(c) for c in pk_cols]
                    if any(v is not None for v in pk_vals):
                        pk_str = str(pk_vals[0]) if len(pk_vals) == 1 else json.dumps(pk_vals)
                        if pk_str in seen_pks:
                            raise RuntimeError(
                                f"Socrata pagination returned duplicate primary_key {','.join(pk_cols)}={pk_str!r} "
                                f"on {name} at offset={offset}; aborting unstable pagination"
                            )
                        seen_pks.add(pk_str)
            for r in batch:
                extract_geo_coords(r, name, cfg.get("geo_point"))
            w_rows.extend(batch)
            if len(batch) < limit:
                break
            offset += len(batch)
        if window_cap is not None and len(w_rows) >= window_cap:
            truncated = True
            return w_rows

        # Allow live inserts only on changing event feeds. A reference snapshot must match its
        # publisher's own count, even when a corrected edition has fewer rows than the previous one.
        exact = cfg.get("cadence") == "snapshot" or expected_upstream_count <= 100
        tol = 0 if exact else max(10, int(expected_upstream_count * 0.0005))
        if abs(len(w_rows) - expected_upstream_count) > tol:
            raise RuntimeError(
                f"Socrata pagination completeness mismatch on {name}: fetched {len(w_rows):,d} rows "
                f"vs upstream count(*)={expected_upstream_count:,d} "
                f"(diff={len(w_rows) - expected_upstream_count:+,d}, allowed tolerance=±{tol:,d})"
            )
        return w_rows

    if declared:
        clauses = [c for c in (cfg.get("where"), _preset_predicate(name, cfg, preset_name)) if c]
        date_clauses: list[str | None] = [None]
        if uses_date_window(cfg):
            dt_col = select.get(cfg["date_column"], cfg["date_column"])
            first = window_start(cfg, preset_cfg["start_date"])
            after = (date.fromisoformat(preset_cfg["end_date"]) + timedelta(days=1)).isoformat()
            date_clauses = [
                f"{dt_col} >= '{a}T00:00:00.000' AND {dt_col} < '{b}T00:00:00.000'"
                for a, b in _date_spans(first, after, monthly=monthly)
            ]
        # Aggregated rows have no `:id`; their group columns are already a total order
        order = [cfg["order_by"]] if cfg.get("order_by") else ([] if group_by else list(pk_cols))
        order += group_by or ([] if ":id" in order else [":id"])
        rows: list[dict[str, Any]] = []
        for date_clause in date_clauses:
            where = " AND ".join(f"({c})" for c in (*clauses, date_clause) if c) or None
            rows += fetch_window(where, ",".join(order), max_rows - len(rows))
            if truncated:
                break
    elif cat == "fact":
        dt_col = cfg["date_column"]
        start = preset_cfg["start_date"]
        after = (date.fromisoformat(preset_cfg["end_date"]) + timedelta(days=1)).isoformat()
        # Fetch disjoint chronological ranges in order. A single OR across carry-in and new
        # cases makes DataSF rescan its entire 311 history on each page of the result.
        windows = [(start, after, None)]
        if name == "raw_311_cases":
            carry_in = (date.fromisoformat(start) - timedelta(days=365)).isoformat()
            windows.insert(0, (carry_in, start, f"closed_date IS NULL OR closed_date >= '{start}T00:00:00.000'"))
        sub = _subsample_clause(name, dt_col, preset_name)
        rows = []
        spans = (
            (lower, upper, extra)
            for a, b, extra in windows
            for lower, upper in _date_spans(a, b, monthly=monthly)
        )
        for lower, upper, extra in spans:
            where = f"{dt_col} >= '{lower}T00:00:00.000' AND {dt_col} < '{upper}T00:00:00.000'"
            if extra:
                where += f" AND ({extra})"
            if sub:
                where += f" AND ({sub})"
            rows += fetch_window(where, f"{dt_col} ASC, :id ASC", max_rows - len(rows))
            if truncated:
                break
    elif name == "raw_businesses":
        # Paginate ALL SF businesses overlapping [start_date, end_date] (~102k-122k rows, zero truncation!)
        where = (
            f"city = 'San Francisco' "
            f"AND (location_end_date IS NULL OR location_end_date >= '{preset_cfg['start_date']}T00:00:00.000') "
            f"AND (location_start_date IS NULL OR location_start_date <= '{preset_cfg['end_date']}T23:59:59.999')"
        )
        rows = fetch_window(where, "uniqueid ASC, :id ASC", None)
    elif name == "raw_addresses":
        # Paginate ALL SF EAS addresses in full (~230k rows) so EAS address -> block_cnn matching has zero tail-truncation bias!
        rows = fetch_window(None, "eas_address_id ASC, :id ASC", None)
    else:
        order_expr = f"{pk} ASC, :id ASC" if pk else ":id ASC"
        rows = fetch_window(None, order_expr, max_rows)

    if truncated:
        # Never persist truncated Parquet AND never delete a previously valid Parquet on disk!
        return name, len(rows), time.monotonic() - t0, True, {}

    allow_empty = empty_allowed(cfg, "custom" if is_custom_window else preset_name)
    if not rows and not allow_empty:
        raise RuntimeError(f"Socrata query returned 0 rows for {name} (preset={preset_name})")

    if cfg.get("street_block"):
        for row in rows:
            street = (row.get("street_name") or "").upper()
            row["street_name"] = street if re.fullmatch(STREET_ONLY, street) else None
            if "direction" in raw_cols and not re.fullmatch(r"[NSEW]B", row.get("direction") or ""):
                raise RuntimeError(f"{name} has an unrecognized camera direction")
    n = rows_to_parquet(rows, get_raw_schema_columns(name), out_path, allow_empty=allow_empty)
    return name, n, time.monotonic() - t0, False, {}


# Cloud amount in eighths of sky for each LCD sky-condition contraction. Layers are reported as summed
# coverage, so the largest layer of a report is its total sky cover. VV is a fully obscured sky.
SKY_COVER_OKTAS = {"CLR": 0, "SKC": 0, "FEW": 2, "SCT": 4, "BKN": 7, "OVC": 8, "VV": 8}
_SKY_LAYER_RE = re.compile(rf"\b({'|'.join(SKY_COVER_OKTAS)}):\d\d")


def daily_cloud_cover_pct(reports: list[dict[str, str]]) -> dict[str, float]:
    """Mean hourly sky cover (percent) per day from LCD rows, using routine hourly METARs (FM-15) only.

    A day with no FM-15 sky reading is absent from the result.
    """
    hours: dict[str, int] = {}
    for r in sorted(reports, key=lambda r: r["DATE"]):
        layers = _SKY_LAYER_RE.findall(r.get("HourlySkyConditions") or "")
        if r.get("REPORT_TYPE") == "FM-15" and layers:
            hours[r["DATE"][:13]] = max(SKY_COVER_OKTAS[c] for c in layers)
    days: dict[str, list[int]] = {}
    for hour, oktas in hours.items():
        days.setdefault(hour[:10], []).append(oktas)
    return {day: round(100.0 * sum(v) / (8 * len(v)), 1) for day, v in days.items()}


def noaa_daily_weather_rows(
    client: httpx.Client, cfg: dict[str, Any], start_date: str, end_date: str
) -> list[dict[str, Any]]:
    """Daily weather for one station from the NOAA NCEI Access Data Service.

    Days are midnight to midnight local standard time all year. Days NOAA has not published yet are absent,
    and a measurement NOAA does not report stays NULL.
    """
    base = {"stations": cfg["station_id"], "startDate": start_date, "endDate": end_date}
    daily = http_get_with_retry(
        client,
        cfg["url"],
        params={
            **base,
            "dataset": "daily-summaries",
            "dataTypes": "TMAX,TMIN,PRCP,AWND,WSF2",
            "units": "metric",
            "format": "json",
        },
    ).json()

    cloud: dict[str, float] = {}
    # One request per calendar year keeps each hourly response to about 1 MB
    for year in range(int(start_date[:4]), int(end_date[:4]) + 1):
        resp = http_get_with_retry(
            client,
            cfg["url"],
            params={
                **base,
                "startDate": max(start_date, f"{year}-01-01"),
                "endDate": min(end_date, f"{year}-12-31"),
                "dataset": "local-climatological-data-v2",
                "dataTypes": "HourlySkyConditions",
                "format": "csv",
            },
        )
        reports = csv.DictReader(io.StringIO(resp.text))
        if not {"DATE", "REPORT_TYPE", "HourlySkyConditions"} <= set(reports.fieldnames or ()):
            raise RuntimeError(f"NOAA: missing fields in {year} hourly sky observations")
        cloud.update(daily_cloud_cover_pct(list(reports)))

    def num(row: dict[str, str], key: str, scale: float = 1.0) -> float | None:
        value = (row.get(key) or "").strip()
        return round(float(value) * scale, 1) if value else None

    return [
        {
            "weather_date": r["DATE"],
            "temp_max_c": num(r, "TMAX"),
            "temp_min_c": num(r, "TMIN"),
            "precipitation_mm": num(r, "PRCP"),
            "wind_speed_max_kmh": num(r, "WSF2", 3.6),
            "cloud_cover_mean_pct": cloud.get(r["DATE"]),
        }
        for r in sorted(daily, key=lambda r: r["DATE"])
    ]


def fetch_weather(
    client: httpx.Client,
    cfg: dict[str, Any],
    preset_cfg: dict[str, Any],
    out_path: Path,
) -> tuple[str, int, float, bool, dict[str, Any]]:
    t0 = time.monotonic()
    rows = noaa_daily_weather_rows(client, cfg, preset_cfg["start_date"], preset_cfg["end_date"])
    if not rows:
        raise RuntimeError("NOAA returned 0 daily weather rows")
    n = rows_to_parquet(rows, get_raw_schema_columns("raw_weather_daily"), out_path)
    return "raw_weather_daily", n, time.monotonic() - t0, False, {}


def fetch_baywheels(
    client: httpx.Client,
    cfg: dict[str, Any],
    preset_cfg: dict[str, Any],
    out_path: Path,
    *,
    allow_missing_unpublished: bool = False,
    today: date | None = None,
) -> tuple[str, int, float, bool, dict[str, Any]]:
    t0 = time.monotonic()
    rows, meta = fetch_baywheels_range(
        client, cfg, preset_cfg["baywheels_months"], preset_cfg["start_date"], preset_cfg["end_date"],
        preset_cfg["max_bike_rows_per_month"], allow_missing_unpublished=allow_missing_unpublished, today=today,
    )
    n = rows_to_parquet(rows, get_raw_schema_columns("raw_bike_trips"), out_path)
    return "raw_bike_trips", n, time.monotonic() - t0, False, meta


def fetch_baywheels_range(
    client: httpx.Client,
    cfg: dict[str, Any],
    months: list[str],
    start_d: str,
    end_d: str,
    cap_per_month: int,
    *,
    allow_missing_unpublished: bool,
    incremental: bool = False,
    today: date | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Use the same validation for a full fetch and a delta. A delta samples whole months
    before slicing to the delta dates, keeping the chosen rides stable across replay ticks.
    """
    bucket_url = cfg["bucket_url"]
    cols = get_raw_schema_columns("raw_bike_trips")
    rows: list[dict[str, Any]] = []
    archive_keys: list[str] = []
    archive_sha256s: dict[str, str] = {}
    skipped_months: list[str] = []
    capped = False
    deduped_rows = 0

    for idx, ym in enumerate(months):
        ym_dash = f"{ym[:4]}-{ym[4:6]}"
        list_resp = http_get_with_retry(client, f"{bucket_url}?list-type=2&prefix={ym}", timeout=SHORT_HTTP_TIMEOUT)
        root = ET.fromstring(list_resp.text)
        keys = sorted(
            el.text
            for el in root.iter()
            if el.tag.endswith("Key") and el.text and el.text.endswith(".zip")
        )
        if len(keys) == 0 and allow_missing_unpublished:
            trailing_suffix = months[idx:]
            if all(_is_allowable_unpublished_month(m, today=today) for m in trailing_suffix):
                skipped_months.append(ym)
                print(
                    f"  WARN raw_bike_trips: skipping unpublished trailing Bay Wheels S3 month {ym} (0 archives on S3)",
                    file=sys.stderr,
                )
                continue
            raise RuntimeError(
                f"Bay Wheels .zip archive missing on S3 for closed/interior month {ym} "
                f"(only trailing current/unclosed calendar month may be skipped)"
            )
        if len(keys) != 1:
            raise RuntimeError(
                f"Expected exactly 1 Bay Wheels .zip archive for prefix={ym}, found {len(keys)}: {keys}"
            )
        key = keys[0]
        zip_url = f"{bucket_url}/{urllib.parse.quote(key, safe='/')}"
        zip_resp = http_get_with_retry(client, zip_url, timeout=DEFAULT_HTTP_TIMEOUT)
        archive_keys.append(key)
        archive_sha256s[key] = hashlib.sha256(zip_resp.content).hexdigest()
        with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as zf:
            csv_names = [n for n in zf.namelist() if n.endswith(".csv") and not n.startswith("__MACOSX")]
            if len(csv_names) != 1:
                raise RuntimeError(
                    f"Bay Wheels zip {key} expected exactly 1 CSV file, found {len(csv_names)}: {csv_names}"
                )
            by_ride_id: dict[str, dict[str, Any]] = {}
            with zf.open(csv_names[0]) as fh:
                reader = csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8", errors="replace"))
                missing = set(cols) - set(reader.fieldnames or ())
                if missing:
                    raise RuntimeError(f"Bay Wheels month {ym} missing CSV columns: {sorted(missing)}")
                for rec in reader:
                    started = (rec.get("started_at") or "")[:10]
                    # Filter strictly to the archive's own YYYY-MM calendar month and preset window
                    if started[:7] != ym_dash or (not incremental and not start_d <= started <= end_d):
                        continue
                    try:
                        slat = float(rec.get("start_lat") or 0)
                        slng = float(rec.get("start_lng") or 0)
                    except ValueError:
                        continue
                    if not (37.70 <= slat <= 37.82 and -122.52 <= slng <= -122.35):
                        continue
                    rid = (rec.get("ride_id") or "").strip()
                    if not rid:
                        continue
                    row_dict = {c: rec.get(c) for c in cols}
                    prev = by_ride_id.get(rid)
                    if prev is not None:
                        deduped_rows += 1
                        prev_key = (prev.get("started_at") or "", prev.get("ended_at") or "")
                        cur_key = (row_dict.get("started_at") or "", row_dict.get("ended_at") or "")
                        if cur_key > prev_key:
                            by_ride_id[rid] = row_dict
                    else:
                        by_ride_id[rid] = row_dict
            if not by_ride_id:
                raise RuntimeError(f"Bay Wheels month {ym} produced 0 San Francisco trips within {ym_dash} ({start_d}..{end_d})")
            if len(by_ride_id) > cap_per_month:
                capped = True
            # Deterministic hash ordering across the full month so cap_per_month covers ALL days evenly
            month_candidates = [
                (zlib.crc32(rid.encode("utf-8")), rid, rec)
                for rid, rec in by_ride_id.items()
            ]
            month_candidates.sort(key=lambda triple: (triple[0], triple[1]))
            selected = [
                rec for _, _, rec in month_candidates[:cap_per_month]
                if start_d <= rec["started_at"][:10] <= end_d
            ]
            if not selected:
                raise RuntimeError(f"Bay Wheels month {ym} produced 0 sampled trips within {start_d}..{end_d}")
            rows.extend(selected)

    if not rows and not (incremental and skipped_months):
        raise RuntimeError("Bay Wheels fetch produced 0 rows")

    # Cross-month PK uniqueness guard (strict YYYY-MM filtering prevents cross-month dups, but enforce defensively)
    global_by_ride: dict[str, dict[str, Any]] = {}
    for rec in rows:
        rid = rec["ride_id"]
        prev = global_by_ride.get(rid)
        if prev is not None:
            deduped_rows += 1
            if ((rec.get("started_at") or ""), (rec.get("ended_at") or "")) > ((prev.get("started_at") or ""), (prev.get("ended_at") or "")):
                global_by_ride[rid] = rec
        else:
            global_by_ride[rid] = rec
    rows = list(global_by_ride.values())

    extra_meta = {
        "archive_keys": archive_keys,
        "archive_sha256s": archive_sha256s,
        "capped": capped,
        "deduped_rows": deduped_rows,
    }
    if skipped_months:
        extra_meta["skipped_unpublished_months"] = skipped_months
    return rows, extra_meta


def publish_staged_batch(
    out_dir: Path,
    staged_commits: list[tuple[str, Path, Path, dict[str, Any]]],
    receipt_path: Path,
    receipt_payload: dict[str, Any] | None = None,
    *,
    receipt_builder: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    pre_publish_validator: Callable[[dict[str, Any]], None] | None = None,
    post_commit_staged_builder: Callable[[Path], list[tuple[Path, Path]]] | None = None,
    staging_dir: Path | None = None,
    replace_fn: Callable[[Path, Path], None] = os.replace,
) -> None:
    """Atomically publish all validated staged Parquets + `_fetch_receipt.json` + coverage metadata
    with Ctrl-C safe rollback.

    Acquires an exclusive flock on `.fetch.lock` BEFORE reading/building the staged receipt, running
    any lock-held `pre_publish_validator` (e.g. strict-sha256 verification of the complete proposed
    generation + proposed receipt), replacing any live file, or computing/publishing coverage
    metadata via `post_commit_staged_builder` (and never unlinks `.fetch.lock` while held). Moves
    overwritten live files into a sibling backup directory and catches `BaseException` (including
    `KeyboardInterrupt`) so every prior live file + receipt + coverage artifact is restored cleanly;
    if a second interrupt or OSError aborts rollback mid-way, `backup_dir` is preserved untouched.
    """
    if receipt_payload is None and receipt_builder is None:
        raise ValueError("publish_staged_batch requires either receipt_payload or receipt_builder")
    pid = os.getpid()
    own_staging = staging_dir is None
    sdir = staging_dir or (out_dir / f".staging.{pid}")
    sdir.mkdir(parents=True, exist_ok=True)
    backup_dir = out_dir / f".backup.{pid}"
    if backup_dir.exists():
        shutil.rmtree(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)

    staged_receipt = sdir / receipt_path.name
    post_commit_staged: list[tuple[Path, Path]] = []
    moved_backups: list[tuple[Path, Path]] = []
    newly_created: list[Path] = []
    lock_path = out_dir / ".fetch.lock"
    rollback_ok = True

    try:
        with lock_path.open("a+") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
            try:
                if receipt_builder is not None:
                    live_receipt: dict[str, Any] = {}
                    if receipt_path.exists():
                        try:
                            parsed = json.loads(receipt_path.read_text())
                            if isinstance(parsed, dict):
                                live_receipt = parsed
                        except Exception:
                            live_receipt = {}
                    payload = receipt_builder(live_receipt)
                else:
                    payload = receipt_payload
                if pre_publish_validator is not None:
                    pre_publish_validator(payload)
                staged_receipt.write_text(json.dumps(payload, indent=2) + "\n")

                for _, sp, dst, _ in staged_commits:
                    if dst.exists():
                        bkp = backup_dir / dst.name
                        # Record backup BEFORE moving live file so a KeyboardInterrupt immediately
                        # after rename still restores `bkp -> dst` cleanly!
                        moved_backups.append((dst, bkp))
                        replace_fn(dst, bkp)
                    else:
                        newly_created.append(dst)
                    replace_fn(sp, dst)

                if receipt_path.exists():
                    rbkp = backup_dir / receipt_path.name
                    moved_backups.append((receipt_path, rbkp))
                    replace_fn(receipt_path, rbkp)
                else:
                    newly_created.append(receipt_path)
                replace_fn(staged_receipt, receipt_path)

                if post_commit_staged_builder is not None:
                    post_commit_staged = list(post_commit_staged_builder(sdir))
                    for sp, dst in post_commit_staged:
                        if dst.exists():
                            bkp = backup_dir / dst.name
                            moved_backups.append((dst, bkp))
                            replace_fn(dst, bkp)
                        else:
                            newly_created.append(dst)
                        replace_fn(sp, dst)
            except BaseException:
                # Start pessimistic (`rollback_ok = False`) and set True ONLY after every backup
                # restore completes so a second KeyboardInterrupt mid-rollback NEVER deletes backups!
                rollback_ok = False
                all_restored = True
                for dst in reversed(newly_created):
                    if dst.exists():
                        try:
                            dst.unlink()
                        except OSError:
                            all_restored = False
                for dst, bkp in reversed(moved_backups):
                    if bkp.exists():
                        try:
                            os.replace(bkp, dst)
                        except OSError:
                            all_restored = False
                rollback_ok = all_restored
                raise
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
    finally:
        # Clean up backup & staging directories on success or clean rollback (never unlink .fetch.lock!)
        for _, sp, _, _ in staged_commits:
            if sp.exists():
                try:
                    sp.unlink()
                except OSError:
                    pass
        for sp, _ in post_commit_staged:
            if sp.exists():
                try:
                    sp.unlink()
                except OSError:
                    pass
        if staged_receipt.exists():
            try:
                staged_receipt.unlink()
            except OSError:
                pass
        if not rollback_ok and backup_dir.exists():
            print(
                f"[sf_civic] WARNING: incomplete rollback during staged publish; backups preserved in {backup_dir}",
                file=sys.stderr,
            )
        if rollback_ok and backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)
        if sdir.exists() and (own_staging or sdir.name.startswith(".staging.")):
            shutil.rmtree(sdir, ignore_errors=True)


def validate_proposed_strict_generation(
    strict_manifest: Path,
    out_dir: Path,
    staged_commits: list[tuple[str, Path, Path, dict[str, Any]]],
    preset: str,
    targets: list[str],
    staging_dir: Path,
    *,
    proposed_receipt: dict[str, Any] | None = None,
) -> None:
    """Verify the complete proposed generation (staged replacements + cached live tables + proposed
    `_fetch_receipt.json`) against `strict_manifest` in `strict-sha256` mode BEFORE publishing any
    staged file or receipt into `out_dir`."""
    from verify_snapshot import verify_snapshot

    staged_map = {tname: sp for tname, sp, _, _ in staged_commits}
    strict_dir = staging_dir / ".strict_verify"
    if strict_dir.exists():
        for child in strict_dir.iterdir():
            child.unlink()
        strict_dir.rmdir()
    strict_dir.mkdir(parents=True, exist_ok=True)
    try:
        for tname in targets:
            src_pq = staged_map.get(tname) or (out_dir / f"{tname}.parquet")
            if not src_pq.exists():
                raise RuntimeError(f"Pre-publish strict verification missing Parquet for {tname}: {src_pq}")
            os.symlink(src_pq.resolve(), strict_dir / f"{tname}.parquet")
        if proposed_receipt is not None:
            (strict_dir / "_fetch_receipt.json").write_text(
                json.dumps(proposed_receipt, indent=2) + "\n",
                encoding="utf-8",
            )
        verify_snapshot(strict_manifest, strict_dir, "strict-sha256", preset, selected_tables=targets)
    finally:
        if strict_dir.exists():
            for child in strict_dir.iterdir():
                try:
                    child.unlink()
                except OSError:
                    pass
            try:
                strict_dir.rmdir()
            except OSError:
                pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch real SF civic open datasets to Parquet")
    parser.add_argument(
        "--preset",
        choices=["dev", "medium", "full", "recent", "full_through_2026"],
        default="dev",
    )
    parser.add_argument("--start-date", default=None, help="Custom window start YYYY-MM-DD (overrides preset window)")
    parser.add_argument(
        "--end-date",
        default=None,
        help="Custom window end YYYY-MM-DD (defaults to today when --start-date is passed)",
    )
    parser.add_argument("--suite", default="full", help="Named suite (muni, baywheels, transit, safety, housing, full)")
    parser.add_argument("--sources", nargs="*", default=None, help="Individual raw_* tables or short aliases")
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--only", nargs="*", help="Exact raw_* table names to fetch without spine expansion")
    parser.add_argument("--force", action="store_true", help="Re-download existing Parquet files")
    parser.add_argument("--offline", action="store_true", help="Verify local cached Parquet files & SHA-256 without network access")
    parser.add_argument(
        "--strict-manifest",
        type=Path,
        default=None,
        help="Verify the complete staged generation in strict-sha256 mode against this manifest BEFORE publishing",
    )
    parser.add_argument("--skip-manifest-bounds", action="store_true", help="Skip committed manifest row/month coverage checks during staging validation")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    manifest = yaml.safe_load(MANIFEST_PATH.read_text())
    win = resolve_date_window(
        preset=args.preset,
        start_date=args.start_date,
        end_date=args.end_date,
        manifest=manifest,
    )
    is_custom_window = win.mode == "custom"
    if args.strict_manifest is not None:
        if is_custom_window:
            print(
                "[sf_civic] ERROR: --strict-manifest cannot be combined with custom --start-date/--end-date windows",
                file=sys.stderr,
            )
            return 2
        if not args.strict_manifest.exists():
            print(f"[sf_civic] ERROR: --strict-manifest file not found: {args.strict_manifest}", file=sys.stderr)
            return 1
    if is_custom_window:
        print(f"[sf_civic] custom dates {win.start_date}..{win.end_date}, using {args.preset} sampling and fiscal-year rules")
        preset_cfg = {
            **manifest["presets"][args.preset],
            "start_date": win.start_date,
            "end_date": win.end_date,
            "baywheels_months": win.baywheels_months,
        }
        receipt_preset = win.out_dir_name
    else:
        preset_cfg = manifest["presets"][args.preset]
        receipt_preset = args.preset
    out_dir = args.out_dir or (ROOT_DIR / "data" / "raw" / win.out_dir_name)
    out_dir.mkdir(parents=True, exist_ok=True)

    datasets = manifest["datasets"]
    if args.only:
        targets = parse_sources_arg(args.only)
        invalid = [t for t in targets if t not in datasets]
        if invalid:
            raise SystemExit(f"Unknown table(s) in --only: {', '.join(invalid)}")
        suite_label = f"only({','.join(targets)})"
    else:
        resolved = resolve_suite(args.suite, args.sources)
        targets = resolved.fetch_tables
        suite_label = resolved.name

    base_headers = {"User-Agent": "ehat-sf-civic/0.1"}
    soda_token = os.environ.get("SODA_APP_TOKEN")

    print(
        f"[sf_civic] suite={suite_label} preset={args.preset} window={preset_cfg['start_date']}..{preset_cfg['end_date']} "
        f"tables={len(targets)} out={out_dir}"
    )

    receipt_path = out_dir / "_fetch_receipt.json"
    prev_receipt: dict[str, Any] = {}
    if receipt_path.exists():
        try:
            prev_receipt = json.loads(receipt_path.read_text())
        except Exception:
            prev_receipt = {}
    prev_tables: dict[str, dict[str, Any]] = dict(prev_receipt.get("tables") or {})

    def _table_fingerprint(name: str) -> dict[str, Any]:
        return build_table_fingerprint(name, datasets[name], args.preset, preset_cfg)

    def _has_valid_bike_archive_meta(meta: dict[str, Any] | None) -> bool:
        if not meta:
            return False
        akeys = meta.get("archive_keys")
        ashas = meta.get("archive_sha256s")
        exp_months = list(preset_cfg["baywheels_months"])
        skipped = meta.get("skipped_unpublished_months")
        if skipped is not None:
            if not is_custom_window or not isinstance(skipped, list):
                return False
            if len(set(skipped)) != len(skipped) or not all(isinstance(m, str) and m in exp_months for m in skipped):
                return False
            if skipped and (
                exp_months[-len(skipped):] != skipped
                or not all(_is_allowable_unpublished_month(m) for m in skipped)
            ):
                return False
            effective_months = [m for m in exp_months if m not in set(skipped)]
        else:
            effective_months = exp_months
        if not effective_months or not isinstance(akeys, list) or len(akeys) != len(effective_months):
            return False
        if len(set(akeys)) != len(akeys):
            return False
        for key, ym in zip(akeys, effective_months):
            if not isinstance(key, str) or not key.endswith(".zip") or not key.startswith(ym):
                return False
        if not isinstance(ashas, dict) or set(ashas.keys()) != set(akeys):
            return False
        if not isinstance(meta.get("capped"), bool):
            return False
        deduped = meta.get("deduped_rows")
        if isinstance(deduped, bool) or not isinstance(deduped, int) or deduped < 0:
            return False
        return all(
            isinstance(k, str) and isinstance(ashas.get(k), str) and bool(_SHA256_HEX_RE.fullmatch(ashas[k]))
            for k in akeys
        )

    staging_dir = out_dir / f".staging.{os.getpid()}"
    if not args.offline:
        if staging_dir.exists():
            shutil.rmtree(staging_dir)
        staging_dir.mkdir(parents=True, exist_ok=True)
    download_cache_dir = staging_dir / ".downloads"

    Result = tuple[str, int, float, bool, bool, str, dict[str, Any], Path | None]

    def cached_result(name: str) -> Result | None:
        out_path = out_dir / f"{name}.parquet"
        cfg = datasets[name]
        check_forbidden_columns(name, cfg)
        allow_empty = empty_allowed(cfg, win.preset)
        expected_cols = get_raw_schema_columns(name)
        fp = _table_fingerprint(name)
        prev_meta = prev_tables.get(name)
        prev_trunc = bool(prev_meta.get("truncated", False)) if prev_meta else False
        bike_meta_ok = (datasets[name]["kind"] != "baywheels_s3") or _has_valid_bike_archive_meta(prev_meta)
        meta_matches = bool(
            prev_meta
            and all(prev_meta.get(k) == v for k, v in fp.items())
            and not prev_trunc
            and bike_meta_ok
            and has_source_file_digests(cfg, prev_meta)
        )
        preserved_extra = {
            k: prev_meta[k]
            for k in (
                "archive_keys", "archive_sha256s", "capped", "deduped_rows", "skipped_unpublished_months",
                "source_files", "unpublished_days", "unpublished_months", "fetched_at_utc",
            )
            if prev_meta and k in prev_meta
        }
        if args.offline:
            if not receipt_path.exists():
                raise RuntimeError(f"--offline requires trusted receipt {receipt_path} (missing)")
            prev_sha = prev_meta.get("sha256") if prev_meta else None
            if not isinstance(prev_sha, str) or not _SHA256_HEX_RE.fullmatch(prev_sha):
                raise RuntimeError(f"--offline requires trusted 64-hex sha256 entry for {name} in {receipt_path}")
            if not meta_matches:
                raise RuntimeError(
                    f"--offline fingerprint mismatch on {name}: receipt metadata does not match current preset={args.preset} query/schema/provenance"
                )
            if not out_path.exists():
                raise RuntimeError(f"--offline specified but {out_path} does not exist")
            pf_schema = pq.read_schema(out_path)
            if pf_schema.names != expected_cols:
                raise RuntimeError(f"--offline schema mismatch on {name}: got {pf_schema.names}, expected {expected_cols}")
            digest = _sha256_file(out_path)
            if prev_sha != digest:
                raise RuntimeError(
                    f"--offline SHA-256 mismatch on {name}: disk={digest[:16]}.. != receipt={prev_sha[:16]}.."
                )
            n = pq.read_metadata(out_path).num_rows
            if n <= 0 and not allow_empty:
                raise RuntimeError(f"--offline Parquet for {name} has 0 rows")
            prev_rows = prev_meta.get("rows") if prev_meta else None
            if isinstance(prev_rows, bool) or not isinstance(prev_rows, int) or prev_rows != n:
                raise RuntimeError(f"--offline row-count mismatch on {name}: disk={n} != receipt={prev_rows!r}")
            return name, n, 0.0, True, False, digest, preserved_extra, None
        if out_path.exists() and not args.force and meta_matches:
            prev_sha = prev_meta.get("sha256") if prev_meta else None
            prev_rows = prev_meta.get("rows") if prev_meta else None
            # Refuse online cache reuse whenever previous receipt checksum or row count is missing/invalid!
            if (
                isinstance(prev_sha, str)
                and _SHA256_HEX_RE.fullmatch(prev_sha)
                and not isinstance(prev_rows, bool)
                and isinstance(prev_rows, int)
                and (prev_rows > 0 or allow_empty)
            ):
                pf_schema = pq.read_schema(out_path)
                if pf_schema.names == expected_cols:
                    digest = _sha256_file(out_path)
                    n = pq.read_metadata(out_path).num_rows
                    if prev_sha == digest and prev_rows == n:
                        stale = is_custom_window and stale_custom_window_reason(
                            name, cfg, out_path, prev_meta, preset_cfg["start_date"], preset_cfg["end_date"]
                        )
                        if not stale:
                            return name, n, 0.0, True, prev_trunc, digest, preserved_extra, None
                        print(f"  REFETCH {name}: {stale}")
        return None

    def run_one(name: str) -> Result:
        # Replicas may temporarily serve different revisions. Discard every page
        # of the affected table, including the count, before trying again.
        for attempt in range(DEFAULT_HTTP_ATTEMPTS - 1):
            try:
                return fetch_and_stage(name)
            except PublicationChanged as exc:
                print(f"  RETRY {exc}. Restarting table fetch.", file=sys.stderr)
                time.sleep(2.0 ** (attempt + 1))
        return fetch_and_stage(name)

    def fetch_and_stage(name: str) -> Result:
        cached = bart_cache[name] if name in bart_cache else cached_result(name)
        if cached is not None:
            return cached
        cfg = datasets[name]
        staged_path = staging_dir / f"{name}.parquet"
        kind = cfg["kind"]
        fetch_started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        # Restrict SODA_APP_TOKEN strictly to DataSF Socrata requests (never send to NOAA or Bay Wheels S3!)
        client_headers = dict(base_headers)
        if kind in ("socrata", "socrata_query") and soda_token:
            client_headers["X-App-Token"] = soda_token
        try:
            with httpx.Client(
                headers=client_headers,
                follow_redirects=True,
                timeout=DEFAULT_HTTP_TIMEOUT,
            ) as client:
                if kind == "socrata":
                    tname, n, sec, trunc, extra = fetch_socrata_table(
                        client, name, cfg, args.preset, preset_cfg, staged_path, is_custom_window=is_custom_window
                    )
                elif kind == "noaa_ncei":
                    tname, n, sec, trunc, extra = fetch_weather(client, cfg, preset_cfg, staged_path)
                elif kind == "baywheels_s3":
                    tname, n, sec, trunc, extra = fetch_baywheels(
                        client,
                        cfg,
                        preset_cfg,
                        staged_path,
                        allow_missing_unpublished=is_custom_window,
                    )
                else:
                    from pack_fetchers import PACK_FETCHERS, FetchRequest

                    if kind not in PACK_FETCHERS:
                        raise ValueError(f"Unsupported dataset kind: {kind}")
                    t0 = time.monotonic()
                    extra = PACK_FETCHERS[kind](FetchRequest(
                        name=name,
                        cfg=cfg,
                        preset_name=args.preset,
                        start_date=preset_cfg["start_date"],
                        end_date=preset_cfg["end_date"],
                        out_path=staged_path,
                        client=client,
                        cache_dir=download_cache_dir,
                        is_custom_window=is_custom_window,
                    ))
                    n = pq.read_metadata(staged_path).num_rows
                    tname, sec, trunc = name, time.monotonic() - t0, False
            if trunc:
                if staged_path.exists():
                    staged_path.unlink()
                return tname, n, sec, False, True, "", {}, None
            # Validate staged Parquet (non-empty, schema, complete timestamps/calendar dates, monetary
            # fixed-point grammar, sampling predicate, PKs, caps, email PII, AND committed manifest
            # coverage floors on preset runs) BEFORE replacing any live snapshot file!
            from verify_snapshot import default_manifest_path, validate_staged_parquet

            manifest_path = None if (args.skip_manifest_bounds or is_custom_window) else default_manifest_path(args.preset)
            if manifest_path is not None and not manifest_path.exists():
                manifest_path = None
            validate_staged_parquet(
                name=tname,
                parquet_path=staged_path,
                preset=args.preset,
                extra_meta=extra,
                manifest_path=manifest_path,
                start_date_override=preset_cfg["start_date"] if is_custom_window else None,
                end_date_override=preset_cfg["end_date"] if is_custom_window else None,
                baywheels_months_override=preset_cfg["baywheels_months"] if is_custom_window else None,
                is_custom_window=is_custom_window,
                skipped_unpublished_months=(extra.get("skipped_unpublished_months") if extra else None),
            )
            digest = _sha256_file(staged_path)
            if cfg.get("pack") == "finance" or kind == "usgs_fdsn":
                # A replay needs the original observation date for open fiscal years and partial days.
                extra = {**extra, "fetched_at_utc": fetch_started}
            return tname, n, sec, False, False, digest, extra, staged_path
        except BaseException:
            if staged_path.exists():
                try:
                    staged_path.unlink()
                except OSError:
                    pass
            raise

    failures: list[tuple[str, str]] = []
    truncated_tables: list[str] = []
    succeeded: list[str] = []
    staged_commits: list[tuple[str, Path, Path, dict[str, Any]]] = []
    updated_tables: dict[str, dict[str, Any]] = dict(prev_tables)
    total_rows = 0
    try:
        # Reuse both BART products together or rebuild both from one shared download.
        bart_cache = {n: cached_result(n) for n in targets if datasets[n]["kind"] == "bart_od"}
        if None in bart_cache.values():
            bart_cache = dict.fromkeys(bart_cache)
        elif len(bart_cache) > 1:
            try:
                check_bart_archives(datasets, prev_tables, bart_cache)
            except RuntimeError:
                if args.offline:
                    raise
                bart_cache = dict.fromkeys(bart_cache)

        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(run_one, name): name for name in targets}
            for fut in concurrent.futures.as_completed(futs):
                name = futs[fut]
                try:
                    tname, n, sec, cached, trunc, digest, extra, staged_path = fut.result()
                    if trunc:
                        truncated_tables.append(tname)
                        print(f"  ERR {tname:26s} {n:8,d} rows  ({sec:5.1f}s [TRUNCATED_AT_CAP])", file=sys.stderr)
                    else:
                        if n <= 0 and not empty_allowed(datasets[tname], win.preset):
                            raise RuntimeError(f"Table {tname} yielded 0 rows")
                        total_rows += n
                        succeeded.append(tname)
                        entry = {
                            **_table_fingerprint(tname),
                            "rows": n,
                            "truncated": False,
                            "sha256": digest,
                        }
                        if n == 0:
                            entry["allowed_empty"] = True
                        if extra:
                            entry.update(extra)
                        if staged_path is not None:
                            staged_commits.append((tname, staged_path, out_dir / f"{tname}.parquet", entry))
                        else:
                            updated_tables[tname] = entry
                        tag = "OFFLINE" if args.offline else ("CACHED" if cached else f"{sec:5.1f}s")
                        print(f"  OK  {tname:26s} {n:8,d} rows  ({tag}, sha256={digest[:12]})")
                except Exception as exc:
                    failures.append((name, str(exc)))
                    print(f"  ERR {name:26s} {exc}", file=sys.stderr)

        # Atomic staged publication: if ANY table in the run failed or truncated, discard ALL staged
        # files and preserve every previously valid Parquet and _fetch_receipt.json untouched!
        if failures or truncated_tables:
            if truncated_tables:
                print(
                    f"[sf_civic] ERROR: table(s) hit row cap (silent truncation is disallowed): "
                    f"{', '.join(sorted(truncated_tables))}",
                    file=sys.stderr,
                )
            print(
                f"[sf_civic] ABORTED staged publish (existing Parquets & receipt preserved untouched): "
                f"{len(failures)} failures, {len(truncated_tables)} truncated",
                file=sys.stderr,
            )
            return 1

        if not args.offline:
            cached_updates: dict[str, dict[str, Any]] = {
                tname: updated_tables[tname]
                for tname in succeeded
                if tname in updated_tables and tname not in {sc[0] for sc in staged_commits}
            }
            staged_names = {tname for tname, _, _, _ in staged_commits}

            def _build_locked_receipt(live_receipt: dict[str, Any]) -> dict[str, Any]:
                # Revalidate every cached table strictly WHILE holding `.fetch.lock` so a concurrent
                # writer's newer live file + receipt entry is NEVER clobbered by a stale cached digest!
                live_tables = dict(live_receipt.get("tables") or {})
                merged_tables = dict(live_tables)
                for tname, entry in cached_updates.items():
                    live_p = out_dir / f"{tname}.parquet"
                    if not live_p.exists():
                        raise RuntimeError(f"Cached table {tname} disappeared before locked publish: {live_p}")
                    disk_sha = _sha256_file(live_p)
                    disk_rows = pq.read_metadata(live_p).num_rows
                    live_entry = live_tables.get(tname)
                    if (
                        isinstance(live_entry, dict)
                        and live_entry.get("sha256") == disk_sha
                        and live_entry.get("rows") == disk_rows
                    ):
                        # Live receipt already matches current disk bytes (including any newer concurrent publish)
                        merged_tables[tname] = live_entry
                    elif entry.get("sha256") == disk_sha and entry.get("rows") == disk_rows:
                        merged_tables[tname] = entry
                    else:
                        raise RuntimeError(
                            f"Concurrent modification detected on cached table {tname} during locked publish: "
                            f"disk sha256={disk_sha[:16]}.. (rows={disk_rows}) matches neither live receipt nor cached digest"
                        )
                for tname, _, _, entry in staged_commits:
                    merged_tables[tname] = entry
                check_bart_archives(datasets, merged_tables, targets)
                present_tables = sorted(
                    ({p.stem for p in out_dir.glob("*.parquet") if p.stem in datasets} | staged_names)
                )
                return {
                    "preset": receipt_preset,
                    "base_preset": args.preset,
                    "is_custom_window": is_custom_window,
                    "suite": suite_label,
                    "start_date": preset_cfg["start_date"],
                    "end_date": preset_cfg["end_date"],
                    "total_rows_requested": total_rows,
                    "present_tables": present_tables,
                    "tables": {k: merged_tables[k] for k in sorted(merged_tables) if k in present_tables},
                    "succeeded": sorted(succeeded),
                    "truncated_at_cap": [],
                    "failures": [],
                }

            strict_validator: Callable[[dict[str, Any]], None] | None = None
            if args.strict_manifest is not None:
                from verify_snapshot import (
                    EXIT_CODE_HASH_DRIFT_ONLY,
                    HASH_DRIFT_REASON_TOKEN,
                    SnapshotHashDriftError,
                )

                strict_manifest_path = args.strict_manifest

                def _validate_locked_strict(proposed_receipt: dict[str, Any]) -> None:
                    validate_proposed_strict_generation(
                        strict_manifest_path,
                        out_dir,
                        staged_commits,
                        args.preset,
                        targets,
                        staging_dir,
                        proposed_receipt=proposed_receipt,
                    )

                strict_validator = _validate_locked_strict

            cov_report_holder: list[dict[str, Any]] = []

            def _build_locked_coverage(sdir: Path) -> list[tuple[Path, Path]]:
                cov_report = build_source_coverage_report(
                    out_dir,
                    win.start_date,
                    win.end_date,
                    preset=win.preset,
                    manifest=manifest,
                )
                cov_report["resolved_window"] = win.to_dict()
                cov_report_holder.clear()
                cov_report_holder.append(cov_report)
                staged_cov_json = sdir / "_source_coverage.json"
                staged_cov_json.write_text(json.dumps(cov_report, indent=2) + "\n", encoding="utf-8")
                staged_cov_pq = sdir / "_sf_civic_source_coverage.parquet"
                write_source_coverage_parquet(cov_report, staged_cov_pq)
                return [
                    (staged_cov_json, out_dir / "_source_coverage.json"),
                    (staged_cov_pq, out_dir / "_sf_civic_source_coverage.parquet"),
                ]

            try:
                publish_staged_batch(
                    out_dir,
                    staged_commits,
                    receipt_path,
                    receipt_builder=_build_locked_receipt,
                    pre_publish_validator=strict_validator,
                    post_commit_staged_builder=_build_locked_coverage,
                    staging_dir=staging_dir,
                )
            except BaseException as exc:
                if args.strict_manifest is not None:
                    if isinstance(exc, SnapshotHashDriftError):
                        print(HASH_DRIFT_REASON_TOKEN, file=sys.stderr)
                        print(
                            f"[sf_civic] ABORTED pre-publish strict verification (existing Parquets & receipt preserved untouched): {exc}",
                            file=sys.stderr,
                        )
                        return EXIT_CODE_HASH_DRIFT_ONLY
                    if isinstance(exc, Exception):
                        print(
                            f"[sf_civic] ABORTED pre-publish strict verification (existing Parquets & receipt preserved untouched): {exc}",
                            file=sys.stderr,
                        )
                        return 1
                raise

            if cov_report_holder:
                print(format_coverage_table(cov_report_holder[0]))
    finally:
        if not args.offline and staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)
    print(f"[sf_civic] finished: {total_rows:,d} total rows, 0 failures, 0 truncated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
