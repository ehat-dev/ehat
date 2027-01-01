#!/usr/bin/env python3
"""Write or verify `snapshots/manifest*.json` referencing authoritative public URLs,
date-window/per-month/endpoint/carry-in/sampling invariants, ALL raw PK uniqueness checks,
Bay Wheels archive provenance & monthly caps, zero-PII email checks, and SHA-256 digests.

Supports three verification modes:
  - `internet` (default): verifies every selected Parquet matches its expected schema hash,
    provenance in `sources_manifest.yml`, row count bounds `[min_expected_rows, max_expected_rows]`,
    strict ISO calendar dates (`date.fromisoformat`), bounded endpoint drift (`<= 3` days),
    per-month row floors (`min_expected_month_rows`), distinct-day & max-gap coverage,
    row-level Socrata sampling predicate evaluation, mandatory 311 pre-window carry-in coverage,
    Bay Wheels per-month cap & archive provenance, raw PK uniqueness for ALL tables declaring
    `primary_key`, and value-level email PII scan.
  - `local-receipt`: runs all `internet` invariants AND verifies byte-identical SHA-256,
    exact row counts, and full provenance fingerprint (dataset_id, source_url, date_column,
    subsample, query_version, archive_keys/archive_sha256s) against `<raw_dir>/_fetch_receipt.json`.
  - `strict-sha256`: runs all `internet` invariants AND requires exact `reference_rows`,
    byte-identical SHA-256 checksums, exact `min_date`/`max_date`/`distinct_days`/`reference_month_rows`/
    `carry_in_rows` parity against disk Parquets, and matching Bay Wheels archive metadata.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from functools import lru_cache
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import yaml

from arrow_io import sha256_file
from fetch_raw import (
    check_bart_archives,
    STREET_ONLY,
    socrata_select,
    _schema_sha256,
    _subsample_clause,
    build_table_fingerprint,
    get_raw_schema_columns,
    has_source_file_digests,
    SOURCE_FILE_KINDS,
)
from source_coverage import (
    CADENCES,
    LOCAL_TZ,
    _date_col_for_dataset,
    empty_allowed,
    is_pack_source,
    window_dates,
)

ROOT_DIR = Path(__file__).resolve().parents[1]
MANIFEST_YAML = ROOT_DIR / "sources_manifest.yml"
EMAIL_PII_REGEX = r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
# Phone numbers in separated 3-3-4 groups, or 10 bare digits that are not part of a longer code or decimal.
PHONE_PII_REGEX = (
    r"(^|[^0-9.])(1[-. ]?)?(\([2-9][0-9]{2}\) ?|[2-9][0-9]{2}[-. ])[2-9][0-9]{2}[-. ][0-9]{4}($|[^0-9])"
    r"|(^|[^0-9A-Za-z_.-])[2-9][0-9]{2}[2-9][0-9]{6}\.?($|[^0-9A-Za-z_.-])"
)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_DATE_EXACT_RE = r"^\d{4}-\d{2}-\d{2}$"
_ISO_TS_FULL_RE = (
    r"^\d{4}-\d{2}-\d{2}[T ]"
    r"([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]"
    r"(\.[0-9]{1,9})?"
    r"([Zz]|[+-]([01][0-9]|2[0-3]):[0-5][0-9])?$"
)
_ISO_TIME_RE = r"^([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]$"
_SHA256_HEX_RE = re.compile(r"[0-9a-f]{64}")
# Exact fixed-point monetary grammar matching `dbt_project/macros/compat.sql:178-180` (`to_dec`):
# accepts optional sign and optional decimal digits (or leading-dot fraction), rejects scientific notation (`2.50e0`),
# leading `+`, trailing `.`, currency symbols, NaN, and Inf.
_FIXED_POINT_MONEY_RE = r"^-?([0-9]+(\.[0-9]+)?|\.[0-9]+)$"
# Exact compat.sql grammars for universal typed-column cast-loss detection:
_STG_MODELS_DIR = ROOT_DIR / "dbt_project" / "models" / "staging"
_STG_SOURCE_RE = re.compile(r"source\('[^']+',\s*'(raw_\w+)'\)")
_STG_CAST_RE = re.compile(r"\b(to_int|to_dbl|to_dec|to_ts|to_dt|to_bool_flag)\(([^)]+)\)")
_INT_COMPAT_RE = r"^-?[0-9]+(\.0+)?$"
_DBL_COMPAT_RE = r"^-?([0-9]+(\.[0-9]+)?|\.[0-9]+)([eE][+-]?0*([0-2]?[0-9]{1,2}|300))?$"
_DEC_COMPAT_RE = _FIXED_POINT_MONEY_RE
_TS_COMPAT_RE = (
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}"
    r"([ T]([01][0-9]|2[0-3]):[0-5][0-9](:[0-5][0-9](\.[0-9]+)?)?)?$"
)
_DT_COMPAT_RE = (
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}"
    r"([ T]([01][0-9]|2[0-3]):[0-5][0-9](:[0-5][0-9](\.[0-9]+)?)?"
    r"([Zz]|[+-]([01][0-9]|2[0-3]):[0-5][0-9])?)?$"
)
# Exact recognized truthy/falsy vocabulary matching `dbt_project/macros/compat.sql:to_bool_flag`
# (truthy: true/1/y/yes, falsy: false/0/n/no, case-insensitive after trimming; rejects e.g. 'T'/'F').
_BOOL_COMPAT_RE = r"^(?i)(true|false|1|0|y|n|yes|no)$"
_COMPAT_REGEX_BY_CAST: dict[str, str] = {
    "to_int": _INT_COMPAT_RE,
    "to_dbl": _DBL_COMPAT_RE,
    "to_dec": _DEC_COMPAT_RE,
    "to_ts": _TS_COMPAT_RE,
    "to_dt": _DT_COMPAT_RE,
    "to_bool_flag": _BOOL_COMPAT_RE,
}
# Documented real upstream DataSF null placeholder (Fire/EMS out-of-district calls emit literal 'None'):
_ALLOWED_CAST_NULL_PLACEHOLDERS: dict[tuple[str, str], frozenset[str]] = {
    ("raw_fire_ems_calls", "supervisor_district"): frozenset({"None"}),
}
# Historic SF Gold Rush business founding dates (1848+) are valid ISO dates in raw_businesses:
_HISTORIC_DATE_COLUMNS: frozenset[tuple[str, str]] = frozenset(
    {
        ("raw_businesses", "dba_start_date"),
        ("raw_businesses", "location_start_date"),
    }
)
MAX_INTERNET_ENDPOINT_DRIFT_DAYS = 3
MAX_ALLOWED_DAY_GAP_CEILING = 14
MAX_PARKING_DUP_RATIO = 0.005
MAX_PARKING_DUP_ROWS = 2000
MAX_PARKING_NULL_AMT_RATIO = 0.02
MIN_PARKING_MEAN_USD = 0.25
MAX_PARKING_MEAN_USD = 50.00
MIN_PARKING_MEDIAN_USD = 0.10
MAX_PARKING_MEDIAN_USD = 50.00
MAX_PARKING_NEG_RATIO = 0.05
MIN_PARKING_POS_RATIO = 0.50
MAX_PERMIT_NULL_COST_RATIO = 0.25
# On 2026-12-28 NOAA trailed the calendar by up to 12 days (daily summaries) and 21 days (hourly sky conditions)
MAX_WEATHER_CUSTOM_TRAILING_LAG_DAYS = 14
MAX_CLOUD_COVER_LAG_DAYS = 23
WEATHER_MEASUREMENT_COLUMNS: tuple[str, ...] = (
    "temp_max_c",
    "temp_min_c",
    "precipitation_mm",
    "wind_speed_max_kmh",
    "cloud_cover_mean_pct",
)
EXIT_CODE_HASH_DRIFT_ONLY = 3
HASH_DRIFT_REASON_TOKEN = "VERIFY_SNAPSHOT_REASON=HASH_DRIFT_ONLY"


class SnapshotHashDriftError(RuntimeError):
    """Raised ONLY in `strict-sha256` mode when ALL structural/schema/date/provenance/floor/monetary/PK/PII
    invariants PASSED across every table and the SOLE failure is SHA-256 byte drift vs the committed manifest."""

# Baseline floor sanity guards for core SF civic dimensions (enforced even when no preset manifest
# exists yet, e.g., `--preset medium`, preventing short-page publication like 5 of 41 neighborhoods).
BASELINE_DIMENSION_MIN_ROWS: dict[str, int] = {
    "raw_neighborhoods": 40,
    "raw_supervisor_districts": 10,
    "raw_police_precincts": 9,
    "raw_street_blocks": 15_000,
    "raw_addresses": 180_000,
    "raw_businesses": 75_000,
    "raw_muni_stops": 3_000,
    "raw_muni_routes": 50,
    "raw_parking_meters": 20_000,
    "raw_traffic_signals": 1_000,
    "raw_bike_network": 1_500,
}

# Whole-column completeness guard for populated metric-, filter-, dimension-, and timestamp-bearing
# raw columns of the original datasets. Whenever `row_count > 0`, every listed column MUST have at
# least one non-null, non-whitespace, non-placeholder value (`non_empty_count > 0`). This prevents
# silent metric erasure when an upstream API omits or renames a field (materialized as all-NULL by
# `fetch_raw.py` and coerced to FALSE/0 in staging), while preserving legitimate individual row NULLs.
# Every listed column has been verified populated (> 0 non-blank rows) across `dev`, `full`, and `recent`.
REQUIRED_POPULATED_METRIC_COLUMNS: dict[str, tuple[str, ...]] = {
    # Core fact tables (all metric-, filter-, timestamp-, and geography-driving columns verified populated across dev, full, and recent)
    "raw_evictions": (
        "eviction_id",
        "non_payment",
        "breach",
        "nuisance",
        "owner_move_in",
        "ellis_act_withdrawal",
        "capital_improvement",
        "illegal_use",
        "substantial_rehab",
        "demolition",
        "condo_conversion",
        "access_denial",
        "unapproved_subtenant",
        "failure_to_sign_renewal",
        "file_date",
        "neighborhood",
        "supervisor_district",
        "latitude",
        "longitude",
    ),
    "raw_traffic_crashes": (
        "unique_id",
        "case_id_pkey",
        "number_injured",
        "number_killed",
        "collision_datetime",
        "collision_date",
        "collision_severity",
        "dph_col_grp",
        "party1_type",
        "ped_action",
        "lighting",
        "road_surface",
        "weather_1",
        "type_of_collision",
        "cnn_intrsctn_fkey",
        "analysis_neighborhood",
        "supervisor_district",
        "police_district",
        "tb_latitude",
        "tb_longitude",
    ),
    "raw_bike_trips": (
        "ride_id",
        "member_casual",
        "rideable_type",
        "started_at",
        "ended_at",
        "start_station_name",
        "end_station_name",
        "start_lat",
        "start_lng",
        "end_lat",
        "end_lng",
    ),
    "raw_parking_transactions": (
        "gross_paid_amt",
        "session_start_dt",
        "session_end_dt",
        "transmission_datetime",
        "post_id",
        "street_block",
        "payment_type",
        "meter_event_type",
    ),
    "raw_building_permits": (
        "record_id",
        "permit_number",
        "estimated_cost",
        "revised_cost",
        "filed_date",
        "issued_date",
        "approved_date",
        "status_date",
        "status",
        "permit_type",
        "existing_units",
        "proposed_units",
        "adu",
        "neighborhoods_analysis_boundaries",
        "supervisor_district",
        "street_number",
        "street_name",
        "street_suffix",
        "latitude",
        "longitude",
    ),
    "raw_311_cases": (
        "service_request_id",
        "requested_datetime",
        "closed_date",
        "updated_datetime",
        "status_description",
        "service_name",
        "agency_responsible",
        "source",
        "analysis_neighborhood",
        "supervisor_district",
        "police_district",
        "address",
        "lat",
        "long",
    ),
    "raw_fire_ems_calls": (
        "rowid",
        "call_number",
        "incident_number",
        "call_date",
        "received_dttm",
        "entry_dttm",
        "dispatch_dttm",
        "response_dttm",
        "on_scene_dttm",
        "transport_dttm",
        "hospital_dttm",
        "available_dttm",
        "battalion",
        "als_unit",
        "call_type",
        "call_type_group",
        "priority",
        "final_priority",
        "unit_type",
        "station_area",
        "number_of_alarms",
        "neighborhoods_analysis_boundaries",
        "supervisor_district",
        "latitude",
        "longitude",
    ),
    "raw_sfpd_incidents": (
        "row_id",
        "incident_id",
        "incident_number",
        "incident_datetime",
        "incident_date",
        "report_datetime",
        "incident_category",
        "incident_subcategory",
        "resolution",
        "police_district",
        "analysis_neighborhood",
        "supervisor_district",
        "cnn",
        "filed_online",
        "latitude",
        "longitude",
    ),
    # Metric-bearing & core dimension tables
    "raw_weather_daily": (
        "precipitation_mm",
        "temp_max_c",
        "temp_min_c",
        "wind_speed_max_kmh",
        "cloud_cover_mean_pct",
        "weather_date",
    ),
    "raw_businesses": (
        "uniqueid",
        "ttxid",
        "dba_start_date",
        "dba_end_date",
        "location_start_date",
        "location_end_date",
        "administratively_closed",
        "parking_tax",
        "transient_occupancy_tax",
        "self_reported_naics_code",
        "neighborhoods_analysis_boundaries",
        "supervisor_district",
        "latitude",
        "longitude",
    ),
    "raw_neighborhoods": (
        "nhood",
        "sum_acres",
        "sum_sqmi",
    ),
    "raw_police_precincts": (
        "district",
        "shape_area",
    ),
    "raw_supervisor_districts": (
        "supdistpad",
        "supdist",
        "supervisor",
    ),
    "raw_bike_network": (
        "facility_t",
        "length",
        "buffered",
        "raised",
        "greenwave",
        "sharrow",
        "contraflow",
    ),
    "raw_parking_meters": (
        "post_id",
        "active_meter_flag",
        "meter_type",
        "cap_color",
    ),
    "raw_traffic_signals": (
        "cnn",
        "ped_signal",
        "aps",
    ),
    "raw_muni_stops": (
        "stopid",
        "stopname",
        "accessibilitymask",
    ),
    "raw_muni_routes": (
        "route_name",
        "lineabbr",
        "direction",
    ),
    "raw_street_blocks": (
        "cnn",
        "streetname",
        "active",
        "accepted",
    ),
    "raw_addresses": (
        "eas_address_id",
        "cnn",
        "nhood",
        "zip_code",
    ),
}

_MM_LT_RE = re.compile(r"^date_extract_mm\(([a-zA-Z0-9_]+)\)\s*<\s*(\d+)$")
_MM_EQ_SS_RE = re.compile(
    r"^date_extract_mm\(([a-zA-Z0-9_]+)\)\s*=\s*(\d+)\s+AND\s+"
    r"date_extract_ss\(([a-zA-Z0-9_]+)\)\s*>=\s*(\d+)\s+AND\s+"
    r"date_extract_ss\(([a-zA-Z0-9_]+)\)\s*<=\s*(\d+)$"
)
_MM_IN_SS_RE = re.compile(
    r"^date_extract_mm\(([a-zA-Z0-9_]+)\)\s+IN\s*\(([\d,\s]+)\)\s+AND\s+"
    r"date_extract_ss\(([a-zA-Z0-9_]+)\)\s*>=\s*(\d+)\s+AND\s+"
    r"date_extract_ss\(([a-zA-Z0-9_]+)\)\s*<=\s*(\d+)$"
)


def default_manifest_path(preset: str) -> Path:
    """Derive the committed snapshot manifest path from `--preset` (never clobbering `dev`)."""
    if preset == "dev":
        return ROOT_DIR / "snapshots" / "manifest.json"
    return ROOT_DIR / "snapshots" / f"manifest.{preset}.json"


def _expected_months(start_date: str, end_date: str) -> list[str]:
    s = date.fromisoformat(start_date)
    e = date.fromisoformat(end_date)
    months: list[str] = []
    y, m = s.year, s.month
    while (y, m) <= (e.year, e.month):
        months.append(f"{y:04d}-{m:02d}")
        if m == 12:
            y += 1
            m = 1
        else:
            m += 1
    return months


def _effective_date_column(name: str, cfg: dict[str, Any]) -> str | None:
    if is_pack_source(cfg):
        return _date_col_for_dataset(name, cfg)
    if cfg.get("category") == "fact":
        return cfg["date_column"]
    if name == "raw_weather_daily":
        return "weather_date"
    return None


def _expected_subsample(name: str, cfg: dict[str, Any], preset: str) -> str | None:
    if is_pack_source(cfg) or cfg.get("category") != "fact" or cfg.get("kind") != "socrata":
        return None
    return _subsample_clause(name, cfg["date_column"], preset)


def _require_strict_int(val: Any, label: str) -> int:
    """Require an exact Python `int` (rejecting `bool`, `float`, `str`, `None`)."""
    if isinstance(val, bool) or not isinstance(val, int):
        raise RuntimeError(f"{label} must be a strict int (not {type(val).__name__}): {val!r}")
    return val


def _parse_strict_iso_date(val: Any) -> date | None:
    if not isinstance(val, str) or len(val) != 10 or not _ISO_DATE_RE.fullmatch(val):
        return None
    try:
        return date.fromisoformat(val)
    except ValueError:
        return None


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


@lru_cache(maxsize=1)
def load_staging_typed_columns() -> dict[str, dict[str, str]]:
    """Discover every raw column cast via `compat.sql` (`to_int`, `to_dbl`, `to_dec`, `to_ts`, `to_dt`, `to_bool_flag`)
    directly from `dbt_project/models/staging/stg_*.sql` so zero typed columns are ever missed."""
    table_casts: dict[str, dict[str, str]] = {}
    if not _STG_MODELS_DIR.exists():
        raise RuntimeError(f"Missing dbt staging models directory: {_STG_MODELS_DIR}")
    for p in sorted(_STG_MODELS_DIR.rglob("stg_*.sql")):
        text = p.read_text(encoding="utf-8")
        m_src = _STG_SOURCE_RE.search(text)
        if not m_src:
            continue
        raw_tbl = m_src.group(1)
        casts: dict[str, str] = table_casts.setdefault(raw_tbl, {})
        for fn, arg in _STG_CAST_RE.findall(text):
            col = arg.split(",")[0].strip().strip("'\"")
            if "." in col:
                col = col.split(".")[-1]
            if col.startswith("r_") and col[2:] in get_raw_schema_columns(raw_tbl):
                col = col[2:]
            # Prefer stricter `to_ts` when a column is cast with both `to_ts` and `to_dt`.
            if col not in casts or (casts[col] == "to_dt" and fn == "to_ts"):
                casts[col] = fn
    src = yaml.safe_load(MANIFEST_YAML.read_text(encoding="utf-8"))
    missing_tables = sorted(
        name
        for name in src["datasets"]
        if name not in table_casts
    )
    if missing_tables:
        raise RuntimeError(f"Staging typed-column discovery missed raw dataset(s): {missing_tables}")
    return table_casts


def _record_cast_failure(
    cast_failures: dict[str, dict[str, Any]],
    col: str,
    cast_kind: str,
    count: int,
    samples: list[Any],
) -> None:
    if count <= 0:
        return
    entry = cast_failures.setdefault(col, {"cast_kind": cast_kind, "count": 0, "samples": []})
    entry["count"] += int(count)
    for sv in samples:
        if len(entry["samples"]) >= 5:
            break
        entry["samples"].append(repr(sv))


def _format_cast_failures(cast_failures: dict[str, dict[str, Any]]) -> str:
    parts = [
        f"{col}({info['cast_kind']}: {info['count']} bad, samples={info['samples']})"
        for col, info in sorted(cast_failures.items())
    ]
    return "; ".join(parts)


def _parse_subsample_predicate(clause: str | None, expected_col: str | None) -> dict[str, Any] | None:
    """Parse supported Socrata minute/second subsampling clauses into an executable row-level predicate."""
    if clause is None:
        return None
    s = clause.strip()
    m = _MM_LT_RE.match(s)
    if m:
        col, mm_lt = m.group(1), int(m.group(2))
        if expected_col and col != expected_col:
            raise RuntimeError(f"Subsample clause column {col!r} != expected date_column {expected_col!r}")
        return {"mm_allowed": set(range(0, mm_lt)), "ss_min": None, "ss_max": None}

    m = _MM_EQ_SS_RE.match(s)
    if m:
        c1, mm_eq, c2, ss_lo, c3, ss_hi = m.group(1), int(m.group(2)), m.group(3), int(m.group(4)), m.group(5), int(m.group(6))
        if expected_col and ({c1, c2, c3} != {expected_col}):
            raise RuntimeError(f"Subsample clause columns {(c1, c2, c3)} != expected {expected_col!r}")
        return {"mm_allowed": {mm_eq}, "ss_min": ss_lo, "ss_max": ss_hi}

    m = _MM_IN_SS_RE.match(s)
    if m:
        c1, mm_list, c2, ss_lo, c3, ss_hi = m.group(1), m.group(2), m.group(3), int(m.group(4)), m.group(5), int(m.group(6))
        if expected_col and ({c1, c2, c3} != {expected_col}):
            raise RuntimeError(f"Subsample clause columns {(c1, c2, c3)} != expected {expected_col!r}")
        mm_vals = {int(tok.strip()) for tok in mm_list.split(",") if tok.strip()}
        return {"mm_allowed": mm_vals, "ss_min": ss_lo, "ss_max": ss_hi}

    raise RuntimeError(f"Unsupported subsample_clause grammar (refusing to skip evaluation): {clause!r}")


def _eval_subsample_violations(arr: pa.ChunkedArray | pa.Array, pred: dict[str, Any]) -> int:
    """Evaluate a parsed minute/second sampling predicate against EVERY row in an Arrow string array."""
    n_total = len(arr)
    if n_total == 0:
        return 0
    ts_ok = pc.and_(pc.is_valid(arr), pc.match_substring_regex(arr, _ISO_TS_FULL_RE))
    valid_ts = pc.filter(arr, ts_ok)
    if len(valid_ts) == 0:
        return n_total

    mm_int = pc.cast(pc.utf8_slice_codeunits(valid_ts, 14, 16), pa.int32())
    mm_set = pa.array(sorted(pred["mm_allowed"]), type=pa.int32())
    ok_mask = pc.is_in(mm_int, value_set=mm_set)

    if pred["ss_min"] is not None and pred["ss_max"] is not None:
        ss_int = pc.cast(pc.utf8_slice_codeunits(valid_ts, 17, 19), pa.int32())
        ok_mask = pc.and_(
            ok_mask,
            pc.and_(
                pc.greater_equal(ss_int, pred["ss_min"]),
                pc.less_equal(ss_int, pred["ss_max"]),
            ),
        )
    passing = int(pc.sum(ok_mask).as_py() or 0)
    return n_total - passing


def _validate_archive_provenance(
    archive_keys: Any,
    archive_sha256s: Any,
    baywheels_months: list[str],
    label: str,
) -> None:
    if not isinstance(archive_keys, list) or len(archive_keys) != len(baywheels_months):
        raise RuntimeError(
            f"{label}: raw_bike_trips archive_keys must be a list of {len(baywheels_months)} entries, got {archive_keys!r}"
        )
    if len(set(archive_keys)) != len(archive_keys):
        raise RuntimeError(f"{label}: raw_bike_trips archive_keys contains duplicates: {archive_keys!r}")
    for key, ym in zip(archive_keys, baywheels_months):
        if not isinstance(key, str) or not key.endswith(".zip") or not key.startswith(ym):
            raise RuntimeError(
                f"{label}: raw_bike_trips archive_key {key!r} does not match expected month prefix {ym!r} (.zip)"
            )
    if not isinstance(archive_sha256s, dict) or set(archive_sha256s.keys()) != set(archive_keys):
        raise RuntimeError(
            f"{label}: raw_bike_trips archive_sha256s keys must match archive_keys exactly"
        )
    for key in archive_keys:
        digest = archive_sha256s.get(key)
        if not isinstance(digest, str) or not _SHA256_HEX_RE.fullmatch(digest):
            raise RuntimeError(
                f"{label}: raw_bike_trips archive_sha256s[{key!r}] is not a valid 64-hex SHA-256: {digest!r}"
            )


def _scan_parquet_invariants(
    name: str,
    p: Path,
    date_col: str | None,
    start_date: str,
    end_date: str,
    subsample_clause: str | None = None,
    *,
    is_custom_window: bool = False,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Single streaming pass over a Parquet file to verify email PII, universal typed-column
    cast integrity (`compat.sql` grammars), whole-column completeness for metric-bearing columns,
    calendar dates, per-month counts, carry-in validity, and row-level sampling predicate compliance."""
    cfg = cfg or {}
    is_pack = is_pack_source(cfg)
    if is_pack:
        start_date, end_date = _pack_date_bounds(cfg, start_date, end_date)
    pf = pq.ParquetFile(p)
    row_count = int(pf.metadata.num_rows)
    email_hits: dict[str, int] = {}
    phone_hits: dict[str, int] = {}
    parsed_pred = _parse_subsample_predicate(subsample_clause, date_col) if subsample_clause else None
    typed_cols = load_staging_typed_columns().get(name, {})
    cast_failures: dict[str, dict[str, Any]] = {}
    typed_date_prefixes: dict[str, set[str]] = {
        c: set() for c, fn in typed_cols.items() if fn in ("to_ts", "to_dt")
    }
    schema_cols = get_raw_schema_columns(name)
    required_populated_cols = (
        tuple(cfg.get("populated_columns") or ())
        if is_pack
        else tuple(dict.fromkeys((*schema_cols, *pf.schema_arrow.names)))
    )
    required_non_empty_counts: dict[str, int] = {c: 0 for c in required_populated_cols}

    allowed_start = (
        (date.fromisoformat(start_date) - timedelta(days=365)).isoformat()
        if name == "raw_311_cases"
        else start_date
    )

    min_date: str | None = None
    max_date: str | None = None
    in_window_min_date: str | None = None
    in_window_max_date: str | None = None
    in_window_days: set[str] = set()
    in_window_month_rows: dict[str, int] = {}
    all_month_rows: dict[str, int] = {}
    null_or_bad_dates = 0
    bad_date_samples: list[str] = []
    bad_time_values = 0
    bad_time_samples: list[str] = []
    out_of_range_dates = 0
    invalid_carryin_rows = 0
    carry_in_rows = 0
    sampling_violations = 0
    is_timestamp_col = date_col is not None and name != "raw_weather_daily"

    for rg_idx in range(pf.num_row_groups):
        tbl = pf.read_row_group(rg_idx)
        for col_name in tbl.column_names:
            arr = tbl[col_name]
            matched = pc.match_substring_regex(arr, EMAIL_PII_REGEX)
            cnt = pc.sum(matched).as_py()
            if cnt and int(cnt) > 0:
                email_hits[col_name] = email_hits.get(col_name, 0) + int(cnt)
            if is_pack and col_name not in (cfg.get("code_columns") or []):
                phone_cnt = pc.sum(pc.match_substring_regex(arr, PHONE_PII_REGEX)).as_py()
                if phone_cnt:
                    phone_hits[col_name] = phone_hits.get(col_name, 0) + int(phone_cnt)

        # Whole-column completeness tracking for metric-, filter-, and timestamp-bearing raw columns
        # (prevents silent metric erasure when an upstream API omits a populated field as all-NULL/blank).
        for col_name in required_populated_cols:
            if col_name not in tbl.column_names:
                continue
            arr = tbl[col_name]
            if arr.null_count == len(arr):
                continue
            non_null = pc.filter(arr, pc.is_valid(arr)) if arr.null_count > 0 else arr
            trimmed = pc.utf8_trim_whitespace(non_null)
            non_blank_mask = pc.greater(pc.utf8_length(trimmed), 0)
            allowed_ph = _ALLOWED_CAST_NULL_PLACEHOLDERS.get((name, col_name))
            if allowed_ph:
                non_blank = pc.filter(trimmed, non_blank_mask)
                if len(non_blank) == 0:
                    continue
                non_blank = pc.filter(
                    non_blank,
                    pc.invert(pc.is_in(non_blank, value_set=pa.array(sorted(allowed_ph), type=pa.string()))),
                )
                required_non_empty_counts[col_name] += len(non_blank)
            else:
                required_non_empty_counts[col_name] += int(pc.sum(non_blank_mask).as_py() or 0)

        # Universal typed-column cast-loss check matching dbt_project/macros/compat.sql grammars
        for col_name, cast_kind in typed_cols.items():
            if col_name not in tbl.column_names:
                continue
            arr = tbl[col_name]
            non_null = pc.filter(arr, pc.is_valid(arr))
            if len(non_null) == 0:
                continue
            trimmed = pc.utf8_trim(non_null, characters=" \t\n\r")
            non_blank = pc.filter(trimmed, pc.greater(pc.utf8_length(trimmed), 0))
            if len(non_blank) == 0:
                continue
            allowed_ph = _ALLOWED_CAST_NULL_PLACEHOLDERS.get((name, col_name))
            if allowed_ph:
                non_blank = pc.filter(
                    non_blank,
                    pc.invert(pc.is_in(non_blank, value_set=pa.array(sorted(allowed_ph), type=pa.string()))),
                )
                if len(non_blank) == 0:
                    continue

            fmt_ok = pc.match_substring_regex(non_blank, _COMPAT_REGEX_BY_CAST[cast_kind])
            bad_mask = pc.invert(fmt_ok)
            n_bad = int(pc.sum(bad_mask).as_py() or 0)
            if n_bad > 0:
                bad_vals = pc.filter(non_blank, bad_mask)[:5].to_pylist()
                _record_cast_failure(cast_failures, col_name, cast_kind, n_bad, bad_vals)

            ok_vals = pc.filter(non_blank, fmt_ok) if n_bad > 0 else non_blank
            if len(ok_vals) == 0:
                continue

            if cast_kind == "to_int":
                # Check 64-bit signed integer overflow on long digit strings (>= 19 chars)
                long_mask = pc.greater_equal(pc.utf8_length(ok_vals), 19)
                if int(pc.sum(long_mask).as_py() or 0) > 0:
                    ov_cnt = 0
                    ov_samples: list[str] = []
                    for s_val in pc.filter(ok_vals, long_mask).to_pylist():
                        norm_s = re.sub(r"\.0+$", "", s_val)
                        iv = int(norm_s)
                        if iv < -9223372036854775808 or iv > 9223372036854775807:
                            ov_cnt += 1
                            if len(ov_samples) < 5:
                                ov_samples.append(s_val)
                    if ov_cnt > 0:
                        _record_cast_failure(cast_failures, col_name, cast_kind, ov_cnt, ov_samples)
            elif cast_kind == "to_dbl":
                f_vals = pc.cast(ok_vals, pa.float64())
                f_bad_mask = pc.or_(pc.invert(pc.is_finite(f_vals)), pc.greater(pc.abs(f_vals), 1e300))
                n_f_bad = int(pc.sum(f_bad_mask).as_py() or 0)
                if n_f_bad > 0:
                    _record_cast_failure(
                        cast_failures, col_name, cast_kind, n_f_bad, pc.filter(ok_vals, f_bad_mask)[:5].to_pylist()
                    )
            elif cast_kind == "to_dec":
                # Check DECIMAL(18, 2) overflow (abs(round(val, 2)) >= 10^16) on long strings
                long_mask = pc.greater_equal(pc.utf8_length(ok_vals), 16)
                if int(pc.sum(long_mask).as_py() or 0) > 0:
                    ov_cnt = 0
                    ov_samples = []
                    for s_val in pc.filter(ok_vals, long_mask).to_pylist():
                        try:
                            dv = abs(Decimal(s_val))
                            if dv >= Decimal("10000000000000000"):
                                ov_cnt += 1
                                if len(ov_samples) < 5:
                                    ov_samples.append(s_val)
                        except InvalidOperation:
                            ov_cnt += 1
                            if len(ov_samples) < 5:
                                ov_samples.append(s_val)
                    if ov_cnt > 0:
                        _record_cast_failure(cast_failures, col_name, cast_kind, ov_cnt, ov_samples)
            elif cast_kind in ("to_ts", "to_dt"):
                prefixes = pc.unique(pc.utf8_slice_codeunits(ok_vals, 0, 10)).to_pylist()
                typed_date_prefixes[col_name].update(prefixes)

        # Validate standalone HH:MM:SS crash time column (`raw_traffic_crashes.collision_time`)
        if name == "raw_traffic_crashes" and "collision_time" in tbl.column_names:
            ct_arr = tbl["collision_time"]
            ct_non_null = pc.filter(ct_arr, pc.is_valid(ct_arr))
            if len(ct_non_null) > 0:
                ct_ok = pc.match_substring_regex(ct_non_null, _ISO_TIME_RE)
                ct_bad = pc.filter(ct_non_null, pc.invert(ct_ok))
                if len(ct_bad) > 0:
                    bad_time_values += len(ct_bad)
                    for sample_v in ct_bad[: max(0, 5 - len(bad_time_samples))].to_pylist():
                        bad_time_samples.append(repr(sample_v))

        if date_col is not None:
            raw_dt_arr = tbl[date_col]
            if parsed_pred is not None:
                sampling_violations += _eval_subsample_violations(raw_dt_arr, parsed_pred)

            # Strictly validate COMPLETE timestamp syntax (HH 00..23, MM 00..59, SS 00..59 + valid trailing
            # fractional/TZ syntax) on every timestamp-based acquisition column, or exact YYYY-MM-DD on weather_date.
            fmt_regex = _ISO_TS_FULL_RE if is_timestamp_col else _ISO_DATE_EXACT_RE
            if is_pack:
                fmt_regex = _DT_COMPAT_RE
            non_null_mask = pc.is_valid(raw_dt_arr)
            if raw_dt_arr.null_count > 0:
                null_or_bad_dates += raw_dt_arr.null_count
            fmt_ok_mask = pc.and_(non_null_mask, pc.match_substring_regex(raw_dt_arr, fmt_regex))
            bad_fmt_mask = pc.and_(non_null_mask, pc.invert(pc.match_substring_regex(raw_dt_arr, fmt_regex)))
            bad_fmt_cnt = int(pc.sum(bad_fmt_mask).as_py() or 0)
            if bad_fmt_cnt > 0:
                null_or_bad_dates += bad_fmt_cnt
                if len(bad_date_samples) < 5:
                    bad_vals = pc.filter(raw_dt_arr, bad_fmt_mask)
                    for sample_v in bad_vals[: 5 - len(bad_date_samples)].to_pylist():
                        bad_date_samples.append(repr(sample_v))

            d_arr = window_dates(raw_dt_arr, cfg)
            d_valid = pc.filter(d_arr, fmt_ok_mask)
            if len(d_valid) > 0:
                vc = pc.value_counts(d_valid)
                for item in vc.to_pylist():
                    d_str = item["values"]
                    cnt = int(item["counts"])
                    parsed_d = _parse_strict_iso_date(d_str)
                    if parsed_d is None:
                        null_or_bad_dates += cnt
                        if len(bad_date_samples) < 5:
                            bad_date_samples.append(repr(d_str))
                        continue
                    if min_date is None or d_str < min_date:
                        min_date = d_str
                    if max_date is None or d_str > max_date:
                        max_date = d_str
                    ym = d_str[:7]
                    all_month_rows[ym] = all_month_rows.get(ym, 0) + cnt
                    if d_str < allowed_start or d_str > end_date:
                        out_of_range_dates += cnt
                    elif start_date <= d_str <= end_date:
                        in_window_days.add(d_str)
                        in_window_month_rows[ym] = in_window_month_rows.get(ym, 0) + cnt
                        if in_window_min_date is None or d_str < in_window_min_date:
                            in_window_min_date = d_str
                        if in_window_max_date is None or d_str > in_window_max_date:
                            in_window_max_date = d_str

                # For raw_311_cases, verify pre-window carry-in rows are strictly open as of window start
                if name == "raw_311_cases":
                    pre_mask = pc.and_(fmt_ok_mask, pc.less(d_arr, start_date))
                    pre_cnt = pc.sum(pre_mask).as_py() or 0
                    if pre_cnt > 0:
                        carry_in_rows += int(pre_cnt)
                        closed_raw_pre = pc.filter(tbl["closed_date"], pre_mask)
                        closed_non_null = pc.filter(closed_raw_pre, pc.is_valid(closed_raw_pre))
                        if len(closed_non_null) > 0:
                            c_fmt_ok = pc.or_(
                                pc.match_substring_regex(closed_non_null, _ISO_TS_FULL_RE),
                                pc.match_substring_regex(closed_non_null, _ISO_DATE_EXACT_RE),
                            )
                            c_bad_fmt = len(closed_non_null) - int(pc.sum(c_fmt_ok).as_py() or 0)
                            if c_bad_fmt > 0:
                                invalid_carryin_rows += c_bad_fmt
                            c_valid_slice = pc.utf8_slice_codeunits(pc.filter(closed_non_null, c_fmt_ok), 0, 10)
                            for c_item in pc.value_counts(c_valid_slice).to_pylist():
                                c_str = c_item["values"]
                                c_cnt = int(c_item["counts"])
                                if _parse_strict_iso_date(c_str) is None or c_str < start_date:
                                    invalid_carryin_rows += c_cnt

    # Validate calendar date validity and Date32/Timestamp year bounds for all typed date/timestamp columns
    for col_name, prefixes in typed_date_prefixes.items():
        if not prefixes:
            continue
        cast_kind = typed_cols[col_name]
        min_bound = date(1800, 1, 1) if (name, col_name) in _HISTORIC_DATE_COLUMNS else date(1900, 1, 1)
        max_bound = date(2299, 12, 31)
        bad_dates: list[str] = []
        for d_str in sorted(prefixes):
            parsed = _parse_strict_iso_date(d_str)
            if parsed is None or parsed < min_bound or parsed > max_bound:
                bad_dates.append(d_str)
        if bad_dates:
            _record_cast_failure(cast_failures, col_name, cast_kind, len(bad_dates), bad_dates[:5])

    if phone_hits:
        raise RuntimeError(
            f"{name} has values shaped like phone numbers (rows per column): {phone_hits}. Drop the column, or list it "
            f"in code_columns if it holds codes or identifiers"
        )

    if row_count > 0 and required_populated_cols:
        may_be_blank: set[str] = set()
        if is_custom_window:
            # In the 2024-26 data no conditional column is blank for more than 8 days in a row
            if date_col is None or (
                in_window_min_date
                and in_window_max_date
                and (date.fromisoformat(in_window_max_date) - date.fromisoformat(in_window_min_date)).days
                < MAX_ALLOWED_DAY_GAP_CEILING
            ):
                may_be_blank.update(cfg.get("conditional_columns") or ())
            if name == "raw_weather_daily":
                # Published later than the daily summary; _check_weather_measurement_completeness applies its own lag
                may_be_blank.add("cloud_cover_mean_pct")
        empty_required_cols = [
            col_name
            for col_name in required_populated_cols
            if required_non_empty_counts.get(col_name, 0) == 0 and col_name not in may_be_blank
        ]
        if empty_required_cols:
            raise RuntimeError(
                f"{name} failed whole-column completeness guard: required metric/dimension column(s) "
                f"{empty_required_cols} have 0 non-null/non-blank values across all {row_count:,d} rows "
                f"(omitted upstream API field or blanked metric column; refusing to silently zero metrics)"
            )

    sorted_days = sorted(in_window_days)
    max_day_gap = 0
    if len(sorted_days) >= 2:
        parsed_days = [date.fromisoformat(d) for d in sorted_days]
        max_day_gap = max((parsed_days[i + 1] - parsed_days[i]).days for i in range(len(parsed_days) - 1))

    return {
        "email_hits": email_hits,
        "cast_failures": cast_failures,
        "required_non_empty_counts": required_non_empty_counts,
        "min_date": min_date,
        "max_date": max_date,
        "in_window_min_date": in_window_min_date,
        "in_window_max_date": in_window_max_date,
        "distinct_days": len(in_window_days),
        "max_day_gap": max_day_gap,
        "populated_months": sorted(in_window_month_rows.keys()),
        "in_window_month_rows": dict(sorted(in_window_month_rows.items())),
        "all_month_rows": dict(sorted(all_month_rows.items())),
        "null_or_bad_dates": null_or_bad_dates,
        "bad_date_samples": bad_date_samples,
        "bad_time_values": bad_time_values,
        "bad_time_samples": bad_time_samples,
        "out_of_range_dates": out_of_range_dates,
        "carry_in_rows": carry_in_rows,
        "invalid_carryin_rows": invalid_carryin_rows,
        "sampling_violations": sampling_violations,
        "allowed_start": allowed_start,
    }


def _pack_date_bounds(cfg: dict[str, Any], start_date: str, end_date: str) -> tuple[str, str]:
    """Return the dates a pack source's rows may carry for the requested window, never before its `data_start`."""
    start_date = max(start_date, cfg.get("data_start", start_date))
    if cfg["cadence"] == "monthly":
        return f"{start_date[:7]}-01", end_date
    return start_date, end_date


def _check_pack_config(name: str, cfg: dict[str, Any], disk_columns: list[str]) -> None:
    """Validate a pack source's manifest fields and that no forbidden column reached the Parquet or a `select`."""
    if cfg.get("cadence") not in CADENCES:
        raise RuntimeError(f"{name} cadence must be one of {CADENCES}: {cfg.get('cadence')!r}")
    lists = {
        k: cfg.get(k) or []
        for k in ("columns", "populated_columns", "conditional_columns", "code_columns", "forbidden_columns", "allow_empty")
    }
    not_lists = [k for k, v in lists.items() if not isinstance(v, list)]
    if not_lists or not lists["columns"]:
        raise RuntimeError(f"{name} needs a non-empty columns list, and lists for: {not_lists}")
    data_start = cfg.get("data_start", "2000-01-01")
    if not isinstance(data_start, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", data_start):
        raise RuntimeError(f"{name} data_start must be a quoted YYYY-MM-DD date: {data_start!r}")
    date.fromisoformat(data_start)
    if cfg.get("split_by_month", False) not in (True, False):
        raise RuntimeError(f"{name} split_by_month must be true or false: {cfg['split_by_month']!r}")
    pk = cfg.get("primary_key") or []
    used = {*(pk if isinstance(pk, list) else [pk]), *lists["populated_columns"], *lists["code_columns"]}
    unknown = sorted(used - {*lists["columns"], *get_raw_schema_columns(name)})
    if unknown:
        raise RuntimeError(f"{name} refers to columns missing from its columns list: {unknown}")
    if stray := sorted(set(lists["conditional_columns"]) - set(lists["populated_columns"])):
        raise RuntimeError(f"{name} conditional_columns must also be populated_columns: {stray}")

    forbidden = {c.lower() for c in lists["forbidden_columns"]}
    leaks = {
        "columns": forbidden & {c.lower() for c in lists["columns"]},
        "Parquet schema": forbidden & {c.lower() for c in disk_columns},
    }
    for col, expr in socrata_select(cfg).items():
        without_literals = re.sub(r"'(?:[^']|'')*'", " ", str(expr))
        leaks[f"select.{col}"] = forbidden & {t.lower() for t in re.findall(r"[A-Za-z_]\w*", without_literals)}
    found = {where: sorted(cols) for where, cols in leaks.items() if cols}
    if found:
        raise RuntimeError(f"{name} uses forbidden_columns: {found}")


def _check_pack_rows(
    con: duckdb.DuckDBPyConnection, name: str, cfg: dict[str, Any], p: Path, n_rows: int, preset: str
) -> None:
    """Enforce `allow_empty`, `min_rows` and the single or composite primary key of a pack source."""
    if n_rows == 0:
        if not empty_allowed(cfg, preset):
            raise RuntimeError(f"{name} has 0 rows and allow_empty does not list {preset}")
        return
    if n_rows < cfg.get("min_rows", 0):
        raise RuntimeError(f"{name} row count {n_rows} below min_rows {cfg['min_rows']}")
    if cfg.get("street_block"):
        direction_check = "or not regexp_full_match(coalesce(direction, ''), '[NSEW]B')" if "direction" in cfg["columns"] else ""
        bad = con.execute(
            f"""select count(*) from read_parquet(?)
                where not regexp_full_match(street_name, ?)
                   or not regexp_full_match(block_start, '0|[0-9]{{1,2}}00')
                   or street_side not in ('odd', 'even')
                   {direction_check}""",
            [str(p), STREET_ONLY],
        ).fetchone()[0]
        if bad:
            raise RuntimeError(f"{name}: {bad} rows contain invalid street or block fields")
    pk = cfg.get("primary_key")
    if pk:
        dups, nulls = _check_pk_unique(con, p, pk if isinstance(pk, list) else [pk])
        if nulls > 0 or dups > 0:
            raise RuntimeError(f"{name} primary_key {pk!r} invalid: nulls={nulls}, duplicates={dups}")


def _check_pack_dates(
    name: str, cfg: dict[str, Any], scan: dict[str, Any], start_date: str, end_date: str, *, is_custom_window: bool = False
) -> None:
    """Check dates and gaps by `cadence`. A source that ends before the window does is partial, not invalid.

    So is a custom window that opens on months without records, when the source may be empty for a whole custom window.
    """
    date_col = cfg["date_column"]
    if scan["null_or_bad_dates"] > 0:
        raise RuntimeError(
            f"{name} has {scan['null_or_bad_dates']} null/malformed dates in {date_col} (samples={scan['bad_date_samples']})"
        )
    if scan["out_of_range_dates"] > 0:
        raise RuntimeError(f"{name} has {scan['out_of_range_dates']} rows outside [{scan['allowed_start']}, {end_date}]")
    if cfg["cadence"] == "sparse":
        return
    exp_months = _expected_months(max(start_date, scan["allowed_start"]), end_date)
    populated = scan["populated_months"]
    missing = sorted(set(exp_months) - set(populated))
    required = exp_months
    if is_custom_window and empty_allowed(cfg, "custom"):
        required = [m for m in exp_months if m >= populated[0]]
    if populated != required[: len(populated)]:
        raise RuntimeError(f"{name} is missing YYYY-MM months before its last one: {missing} (populated={populated})")
    if cfg["cadence"] != "monthly" and scan["max_day_gap"] > MAX_ALLOWED_DAY_GAP_CEILING:
        raise RuntimeError(
            f"{name} max day gap {scan['max_day_gap']} exceeds {MAX_ALLOWED_DAY_GAP_CEILING} for cadence {cfg['cadence']}"
        )
    if missing:
        print(f"[verify_snapshot] PARTIAL {name}: covers {scan['min_date']}..{scan['max_date']}, no rows for {missing}")


_PACK_DATE_FIELDS = (
    "min_date",
    "max_date",
    "in_window_min_date",
    "in_window_max_date",
    "distinct_days",
    "max_day_gap",
    "reference_month_rows",
)


def _projected_rows(cfg: dict[str, Any], rows: int, published: int, months: int) -> int:
    """Keep the normal row-count headroom when a monthly publisher catches up."""
    if cfg.get("cadence") == "monthly" and 0 < published < months:
        return math.ceil(rows * months / published)
    return rows


def _pack_date_entry(cfg: dict[str, Any], ref: dict[str, Any]) -> dict[str, Any]:
    """Return the manifest date fields of a pack source: reference values plus the floors its `cadence` supports."""
    entry = {k: ref[k] for k in _PACK_DATE_FIELDS}
    if cfg["cadence"] != "sparse":
        entry["min_expected_month_rows"] = {
            m: max(1, int(cnt * 0.75)) for m, cnt in ref["reference_month_rows"].items()
        }
    if cfg["cadence"] in ("daily", "hourly"):
        entry["min_expected_distinct_days"] = max(1, int(ref["distinct_days"] * 0.90))
        entry["max_allowed_day_gap"] = max(3, ref["max_day_gap"] + 2)
    return entry


def _check_pack_date_reference(
    name: str, cfg: dict[str, Any], scan: dict[str, Any], expected: dict[str, Any], *, is_exact_ref: bool
) -> None:
    """Compare scanned dates with the committed manifest entry, and reject an entry whose own fields disagree."""
    absent = [k for k in _PACK_DATE_FIELDS if k not in expected]
    if absent:
        raise RuntimeError(f"Manifest entry for {name} is missing {absent} (regenerate with --write)")
    recorded = _pack_date_entry(cfg, expected)
    altered = [k for k, v in recorded.items() if expected.get(k) != v]
    if altered or sum(recorded["reference_month_rows"].values()) != expected["reference_rows"]:
        raise RuntimeError(f"Manifest date fields on {name} are inconsistent (regenerate with --write): {altered}")
    if is_exact_ref:
        actual = {**scan, "reference_month_rows": scan["in_window_month_rows"]}
        differing = [k for k in _PACK_DATE_FIELDS if actual[k] != expected[k]]
        if differing:
            raise RuntimeError(f"Exact date metadata mismatch on {name}: {differing}")
        return
    if cfg["cadence"] == "sparse":
        return
    for m, floor in recorded["min_expected_month_rows"].items():
        if scan["in_window_month_rows"].get(m, 0) < floor:
            raise RuntimeError(f"{name} month {m} rows {scan['in_window_month_rows'].get(m, 0)} < floor {floor}")
    start_drift = abs(
        (date.fromisoformat(scan["in_window_min_date"]) - date.fromisoformat(expected["in_window_min_date"])).days
    )
    # A later end than the reference is the publisher catching up.
    end_loss = (date.fromisoformat(expected["max_date"]) - date.fromisoformat(scan["max_date"])).days
    if max(start_drift, end_loss) > MAX_INTERNET_ENDPOINT_DRIFT_DAYS:
        raise RuntimeError(
            f"{name} covers {scan['in_window_min_date']}..{scan['max_date']}, but the manifest records "
            f"{expected['in_window_min_date']}..{expected['max_date']}"
        )
    if cfg["cadence"] == "monthly":
        return
    if scan["distinct_days"] < recorded["min_expected_distinct_days"]:
        raise RuntimeError(
            f"{name} distinct days {scan['distinct_days']} below floor {recorded['min_expected_distinct_days']}"
        )
    if scan["max_day_gap"] > recorded["max_allowed_day_gap"]:
        raise RuntimeError(f"{name} max day gap {scan['max_day_gap']} exceeds {recorded['max_allowed_day_gap']}")


def _key_sql(pk: str | list[str], alias: str = "") -> str:
    """Return the SQL key expression; nulls inside a composite key compare as empty strings."""
    if isinstance(pk, str):
        return alias + '"' + pk.replace('"', '""') + '"'
    return "row(" + ", ".join(f"coalesce({_key_sql(c, alias)}, '')" for c in pk) + ")"


def _check_pk_unique(con: duckdb.DuckDBPyConnection, p: Path, pk_col: str | list[str]) -> tuple[int, int]:
    """Return `(duplicate_count, null_count)` for `pk_col` in `p`. A list counts as null when every part is blank."""
    p_esc = str(p).replace("'", "''")
    if isinstance(pk_col, list):
        all_blank = " AND ".join(f"trim(coalesce({_key_sql(c)}, '')) = ''" for c in pk_col)
        tot, distinct, nulls = con.execute(
            f"SELECT count(*), count(DISTINCT {_key_sql(pk_col)}), count(*) FILTER (WHERE {all_blank}) "
            f"FROM read_parquet('{p_esc}')"
        ).fetchone()
        return int(tot) - int(distinct), int(nulls)
    pk_esc = pk_col.replace('"', '""')
    tot, distinct, nulls = con.execute(
        f'SELECT count(*), count(DISTINCT "{pk_esc}"), count(*) - count("{pk_esc}") FROM read_parquet(\'{p_esc}\')'
    ).fetchone()
    return int(tot) - int(distinct), int(nulls)


def _check_parking_integrity(con: duckdb.DuckDBPyConnection, p: Path, label: str = "raw_parking_transactions") -> None:
    """Enforce data integrity & monetary plausibility on keyless `raw_parking_transactions`:
    1. Reject ANY non-null/non-empty `gross_paid_amt` failing the exact fixed-point grammar in
       `dbt_project/macros/compat.sql:178-180` (rejects scientific notation like `2.50e0` that silently
       becomes NULL/$0.00 in staging!) or failing DECIMAL(18, 2) cast.
    2. Reject excessive null/blank rate (> 2%) or all-zero `gross_paid_amt` (total revenue <= 0).
    3. Reject implausible per-transaction monetary scale or sign distributions (negative ratio > 5%,
       positive ratio < 50%, mean outside [$0.25, $50.00], or median outside [$0.10, $50.00] —
       catching 100x unit-inflation errors and all-negative-plus-one-outlier attacks).
    4. Reject duplicated Socrata pages (repeated identical 10,000-row blocks) and
       unrealistic exact full-row duplicate ratios (> 0.5% or >= 2,000 duplicate rows).
    """
    p_esc = str(p).replace("'", "''")
    trim_expr = "trim(gross_paid_amt, ' ' || chr(9) || chr(10) || chr(13))"
    dec_re_sql = _FIXED_POINT_MONEY_RE.replace("'", "''")
    valid_dec_expr = (
        f"CASE WHEN gross_paid_amt IS NOT NULL AND {trim_expr} <> '' "
        f"AND regexp_matches({trim_expr}, '{dec_re_sql}') "
        f"THEN try_cast({trim_expr} AS DECIMAL(18, 2)) ELSE NULL END"
    )
    tot, null_amt, bad_fmt_amt, pos_amt, neg_amt, sum_amt, mean_amt, median_amt, distinct_rows = con.execute(
        f"""
        SELECT
            count(*),
            count(*) FILTER (
                WHERE gross_paid_amt IS NULL OR {trim_expr} = ''
            ),
            count(*) FILTER (
                WHERE gross_paid_amt IS NOT NULL
                  AND {trim_expr} <> ''
                  AND (
                      NOT regexp_matches({trim_expr}, '{dec_re_sql}')
                      OR try_cast({trim_expr} AS DECIMAL(18, 2)) IS NULL
                  )
            ),
            count(*) FILTER (WHERE ({valid_dec_expr}) > 0),
            count(*) FILTER (WHERE ({valid_dec_expr}) < 0),
            coalesce(sum({valid_dec_expr}), CAST(0 AS DECIMAL(18, 2))),
            avg(CAST({valid_dec_expr} AS DOUBLE)),
            median(CAST({valid_dec_expr} AS DOUBLE)),
            count(DISTINCT (
                transmission_datetime, post_id, street_block, payment_type,
                meter_event_type, session_start_dt, session_end_dt, gross_paid_amt
            ))
        FROM read_parquet('{p_esc}')
        """
    ).fetchone()
    tot_i = int(tot)
    null_amt_i = int(null_amt)
    bad_fmt_i = int(bad_fmt_amt)
    pos_amt_i = int(pos_amt)
    neg_amt_i = int(neg_amt)
    dist_i = int(distinct_rows)
    if tot_i <= 0:
        raise RuntimeError(f"{label} has 0 rows")

    if bad_fmt_i > 0:
        samples = [
            r[0]
            for r in con.execute(
                f"""
                SELECT gross_paid_amt
                FROM read_parquet('{p_esc}')
                WHERE gross_paid_amt IS NOT NULL
                  AND {trim_expr} <> ''
                  AND (
                      NOT regexp_matches({trim_expr}, '{dec_re_sql}')
                      OR try_cast({trim_expr} AS DECIMAL(18, 2)) IS NULL
                  )
                LIMIT 5
                """
            ).fetchall()
        ]
        raise RuntimeError(
            f"{label} has {bad_fmt_i:,d}/{tot_i:,d} gross_paid_amt values violating compat.sql fixed-point "
            f"DECIMAL(18,2) grammar ({_FIXED_POINT_MONEY_RE!r}); samples={samples!r}"
        )

    null_amt_ratio = null_amt_i / tot_i
    if null_amt_i == tot_i or null_amt_ratio > MAX_PARKING_NULL_AMT_RATIO:
        raise RuntimeError(
            f"{label} has null/blank gross_paid_amt on {null_amt_i:,d}/{tot_i:,d} rows "
            f"({null_amt_ratio:.2%} > {MAX_PARKING_NULL_AMT_RATIO:.0%} max allowed)"
        )

    if pos_amt_i <= 0 or sum_amt <= 0:
        raise RuntimeError(
            f"{label} has all-zero or non-positive gross_paid_amt "
            f"(positive_rows={pos_amt_i:,d}/{tot_i:,d}, sum={sum_amt})"
        )

    valid_amt_i = max(1, tot_i - null_amt_i)
    neg_ratio = neg_amt_i / valid_amt_i
    pos_ratio = pos_amt_i / valid_amt_i
    if neg_ratio > MAX_PARKING_NEG_RATIO or pos_ratio < MIN_PARKING_POS_RATIO:
        raise RuntimeError(
            f"{label} failed monetary sign plausibility: negative={neg_amt_i:,d}/{valid_amt_i:,d} "
            f"({neg_ratio:.2%} > {MAX_PARKING_NEG_RATIO:.0%} max), positive={pos_amt_i:,d}/{valid_amt_i:,d} "
            f"({pos_ratio:.2%} < {MIN_PARKING_POS_RATIO:.0%} min)"
        )
    if (
        mean_amt is None
        or not math.isfinite(float(mean_amt))
        or float(mean_amt) < MIN_PARKING_MEAN_USD
        or float(mean_amt) > MAX_PARKING_MEAN_USD
    ):
        raise RuntimeError(
            f"{label} failed monetary scale plausibility: mean gross_paid_amt=${mean_amt!r} "
            f"outside allowed [${MIN_PARKING_MEAN_USD:.2f}, ${MAX_PARKING_MEAN_USD:.2f}] "
            f"(sum=${sum_amt}, rows={valid_amt_i:,d})"
        )
    if (
        median_amt is None
        or not math.isfinite(float(median_amt))
        or float(median_amt) < MIN_PARKING_MEDIAN_USD
        or float(median_amt) > MAX_PARKING_MEDIAN_USD
    ):
        raise RuntimeError(
            f"{label} failed monetary distribution plausibility: median gross_paid_amt=${median_amt!r} "
            f"outside allowed [${MIN_PARKING_MEDIAN_USD:.2f}, ${MAX_PARKING_MEDIAN_USD:.2f}]"
        )

    dup_rows = tot_i - dist_i
    dup_ratio = dup_rows / tot_i
    if dup_ratio > MAX_PARKING_DUP_RATIO or dup_rows >= MAX_PARKING_DUP_ROWS:
        raise RuntimeError(
            f"{label} has excessive exact full-row duplicates (likely duplicated Socrata page): "
            f"{dup_rows:,d}/{tot_i:,d} rows ({dup_ratio:.2%}; ceiling {MAX_PARKING_DUP_RATIO:.2%} / {MAX_PARKING_DUP_ROWS:,d} rows)"
        )

    # Also detect identical repeated 10,000-row Socrata pages regardless of total table size
    pg_tot, pg_dist = con.execute(
        f"""
        WITH numbered AS (
            SELECT
                row_number() OVER () - 1 AS rn,
                md5(concat_ws(
                    chr(31),
                    coalesce(transmission_datetime, '<NULL>'),
                    coalesce(post_id, '<NULL>'),
                    coalesce(street_block, '<NULL>'),
                    coalesce(payment_type, '<NULL>'),
                    coalesce(meter_event_type, '<NULL>'),
                    coalesce(session_start_dt, '<NULL>'),
                    coalesce(session_end_dt, '<NULL>'),
                    coalesce(gross_paid_amt, '<NULL>')
                )) AS row_hash
            FROM read_parquet('{p_esc}')
        ),
        pages AS (
            SELECT
                CAST(rn // 10000 AS BIGINT) AS page_idx,
                count(*) AS page_rows,
                md5(string_agg(row_hash, ',' ORDER BY rn)) AS page_hash
            FROM numbered
            GROUP BY 1
            HAVING count(*) = 10000
        )
        SELECT count(*), count(DISTINCT page_hash) FROM pages
        """
    ).fetchone()
    if int(pg_tot) > int(pg_dist):
        raise RuntimeError(
            f"{label} contains {int(pg_tot) - int(pg_dist)} duplicated identical 10,000-row Socrata page(s) "
            f"({pg_dist}/{pg_tot} unique full pages)"
        )


def _check_weather_measurement_completeness(
    con: duckdb.DuckDBPyConnection,
    p: Path,
    start_date: str,
    end_date: str,
    *,
    is_custom_window: bool,
    label: str = "raw_weather_daily",
    today: date | None = None,
) -> None:
    """Reject all-NULL weather measurement rows across all measurement columns
    (`temp_max_c`, `temp_min_c`, `precipitation_mm`, `wind_speed_max_kmh`, `cloud_cover_mean_pct`):
      - Pinned presets (`is_custom_window=False`): ZERO rows may have all measurement columns
        NULL/blank, and populated dates must contiguously cover `[start_date, end_date]`.
      - Custom windows (`is_custom_window=True`): ZERO interior/leading rows may be missing or
        all-NULL/blank, and combined trailing missing + trailing all-NULL dates may not exceed
        `MAX_WEATHER_CUSTOM_TRAILING_LAG_DAYS`, nor include days older than that lag counted from today.
      - Both: `precipitation_mm` is required on every populated day (a missing reading is unknown), and
        `cloud_cover_mean_pct` is missing on at most 3 days plus 2% of the days older than
        `MAX_CLOUD_COVER_LAG_DAYS`. A short window or newer days may have no cloud readings.
    """
    today = today or datetime.now(LOCAL_TZ).date()
    p_esc = str(p).replace("'", "''")
    is_null = {
        col: f'("{col}" IS NULL OR trim("{col}", \' \' || chr(9) || chr(10) || chr(13)) = \'\')'
        for col in WEATHER_MEASUREMENT_COLUMNS
    }
    rows = con.execute(
        f"""
        SELECT weather_date, ({' AND '.join(is_null.values())}) AS all_null,
               {is_null['precipitation_mm']} AS no_precip, {is_null['cloud_cover_mean_pct']} AS no_cloud
        FROM read_parquet('{p_esc}')
        ORDER BY weather_date
        """
    ).fetchall()
    if not rows:
        raise RuntimeError(f"{label} has 0 rows")

    null_dates: list[str] = []
    populated_dates: list[str] = []
    no_precip_dates: list[str] = []
    no_cloud_dates: list[str] = []
    cloud_due = (today - timedelta(days=MAX_CLOUD_COVER_LAG_DAYS)).isoformat()
    for raw_dt, is_all_null, no_precip, no_cloud in rows:
        if raw_dt is None:
            raise RuntimeError(f"{label} contains a NULL weather_date")
        ds = str(raw_dt).strip()[:10]
        if ds < start_date or ds > end_date:
            raise RuntimeError(
                f"{label} contains out-of-window weather_date {ds!r} outside [{start_date}, {end_date}]"
            )
        if bool(is_all_null):
            null_dates.append(ds)
        else:
            populated_dates.append(ds)
            if no_precip:
                no_precip_dates.append(ds)
            if no_cloud and ds < cloud_due:
                no_cloud_dates.append(ds)

    if no_precip_dates:
        raise RuntimeError(
            f"{label} has {len(no_precip_dates)} day(s) without precipitation_mm; rainfall coverage is incomplete: "
            f"{no_precip_dates[:5]}"
        )
    cloud_due_days = sum(d < cloud_due for d in populated_dates)
    max_no_cloud = 3 + cloud_due_days // 50
    if len(no_cloud_dates) > max_no_cloud:
        raise RuntimeError(
            f"{label} has {len(no_cloud_dates)} day(s) without cloud_cover_mean_pct (at most {max_no_cloud} allowed "
            f"before {cloud_due}): {no_cloud_dates[:5]}"
        )

    start_d = date.fromisoformat(start_date)
    end_d = date.fromisoformat(end_date)

    if not is_custom_window:
        if null_dates:
            raise RuntimeError(
                f"{label} has {len(null_dates)} all-NULL measurement row(s) on pinned preset "
                f"(0 allowed across {WEATHER_MEASUREMENT_COLUMNS}): {null_dates[:5]}"
            )
        distinct_pop = sorted(set(populated_dates))
        expected_days = (end_d - start_d).days + 1
        if (
            not distinct_pop
            or distinct_pop[0] != start_date
            or distinct_pop[-1] != end_date
            or len(distinct_pop) != expected_days
        ):
            raise RuntimeError(
                f"{label} does not contiguously cover pinned preset [{start_date}, {end_date}] "
                f"(populated={len(distinct_pop)}/{expected_days}, min={distinct_pop[0] if distinct_pop else None}, "
                f"max={distinct_pop[-1] if distinct_pop else None})"
            )
        return

    if not populated_dates:
        raise RuntimeError(
            f"{label} has 0 populated weather measurement rows across {len(rows)} row(s) "
            f"(all rows have all measurement columns NULL/blank)"
        )

    distinct_pop = sorted(set(populated_dates))
    first_populated = distinct_pop[0]
    last_populated = distinct_pop[-1]
    if first_populated != start_date:
        raise RuntimeError(
            f"{label} missing leading populated weather measurement days "
            f"(first_populated={first_populated} != start_date={start_date})"
        )

    interior_nulls = [d for d in null_dates if d <= last_populated]
    if interior_nulls:
        raise RuntimeError(
            f"{label} has {len(interior_nulls)} interior/leading all-NULL measurement row(s) "
            f"(last populated date={last_populated}): {interior_nulls[:5]}"
        )

    last_pop_d = date.fromisoformat(last_populated)
    expected_pop_contiguous = (last_pop_d - start_d).days + 1
    if len(distinct_pop) != expected_pop_contiguous:
        raise RuntimeError(
            f"{label} missing interior populated weather measurement days in {start_date}..{last_populated} "
            f"(observed={len(distinct_pop)}/{expected_pop_contiguous})"
        )

    combined_trailing_lag = (end_d - last_pop_d).days
    distinct_trailing_nulls = sorted(set(null_dates))
    missing_trailing_days = max(0, combined_trailing_lag - len(distinct_trailing_nulls))
    if (
        len(distinct_trailing_nulls) > MAX_WEATHER_CUSTOM_TRAILING_LAG_DAYS
        or combined_trailing_lag > MAX_WEATHER_CUSTOM_TRAILING_LAG_DAYS
    ):
        raise RuntimeError(
            f"{label} trailing all-NULL/missing measurement lag exceeds {MAX_WEATHER_CUSTOM_TRAILING_LAG_DAYS}d "
            f"(missing_trailing={missing_trailing_days}d, all_null_trailing={len(distinct_trailing_nulls)}d "
            f"{distinct_trailing_nulls}, last_populated={last_populated}, end_date={end_date}, "
            f"combined_lag={combined_trailing_lag}d)"
        )
    if combined_trailing_lag and (today - last_pop_d).days > MAX_WEATHER_CUSTOM_TRAILING_LAG_DAYS:
        raise RuntimeError(
            f"{label} ends at {last_populated}, before end_date={end_date}, although NOAA should have published "
            f"later days by {today} (lag tolerance {MAX_WEATHER_CUSTOM_TRAILING_LAG_DAYS}d); fetch the window again"
        )


def _check_permit_monetary_integrity(
    con: duckdb.DuckDBPyConnection, p: Path, label: str = "raw_building_permits"
) -> None:
    """Enforce exact fixed-point monetary grammar (`dbt_project/macros/compat.sql:178-180`) on
    `raw_building_permits.estimated_cost` and `raw_building_permits.revised_cost`."""
    p_esc = str(p).replace("'", "''")
    dec_re_sql = _FIXED_POINT_MONEY_RE.replace("'", "''")
    for col in ("estimated_cost", "revised_cost"):
        trim_expr = f"trim(\"{col}\", ' ' || chr(9) || chr(10) || chr(13))"
        tot, null_cnt, bad_fmt_cnt, pos_cnt, sum_val = con.execute(
            f"""
            SELECT
                count(*),
                count(*) FILTER (WHERE "{col}" IS NULL OR {trim_expr} = ''),
                count(*) FILTER (
                    WHERE "{col}" IS NOT NULL
                      AND {trim_expr} <> ''
                      AND (
                          NOT regexp_matches({trim_expr}, '{dec_re_sql}')
                          OR try_cast({trim_expr} AS DECIMAL(18, 2)) IS NULL
                      )
                ),
                count(*) FILTER (
                    WHERE "{col}" IS NOT NULL
                      AND {trim_expr} <> ''
                      AND regexp_matches({trim_expr}, '{dec_re_sql}')
                      AND try_cast({trim_expr} AS DECIMAL(18, 2)) > 0
                ),
                coalesce(sum(
                    CASE
                        WHEN "{col}" IS NOT NULL
                         AND {trim_expr} <> ''
                         AND regexp_matches({trim_expr}, '{dec_re_sql}')
                        THEN try_cast({trim_expr} AS DECIMAL(18, 2))
                        ELSE NULL
                    END
                ), CAST(0 AS DECIMAL(18, 2)))
            FROM read_parquet('{p_esc}')
            """
        ).fetchone()
        tot_i = int(tot)
        null_i = int(null_cnt)
        bad_i = int(bad_fmt_cnt)
        pos_i = int(pos_cnt)
        if tot_i <= 0:
            raise RuntimeError(f"{label} has 0 rows")
        if bad_i > 0:
            samples = [
                r[0]
                for r in con.execute(
                    f"""
                    SELECT "{col}"
                    FROM read_parquet('{p_esc}')
                    WHERE "{col}" IS NOT NULL
                      AND {trim_expr} <> ''
                      AND (
                          NOT regexp_matches({trim_expr}, '{dec_re_sql}')
                          OR try_cast({trim_expr} AS DECIMAL(18, 2)) IS NULL
                      )
                    LIMIT 5
                    """
                ).fetchall()
            ]
            raise RuntimeError(
                f"{label}.{col} has {bad_i:,d}/{tot_i:,d} values violating compat.sql fixed-point "
                f"DECIMAL(18,2) grammar ({_FIXED_POINT_MONEY_RE!r}); samples={samples!r}"
            )
        null_ratio = null_i / tot_i
        if null_i == tot_i or null_ratio > MAX_PERMIT_NULL_COST_RATIO:
            raise RuntimeError(
                f"{label}.{col} has excessive null/blank values: {null_i:,d}/{tot_i:,d} "
                f"({null_ratio:.2%} > {MAX_PERMIT_NULL_COST_RATIO:.0%} max allowed)"
            )
        if pos_i <= 0 or sum_val <= 0:
            raise RuntimeError(
                f"{label}.{col} has all-zero or non-positive monetary values "
                f"(positive_rows={pos_i:,d}/{tot_i:,d}, sum={sum_val})"
            )


def validate_staged_parquet(
    name: str,
    parquet_path: Path,
    preset: str,
    *,
    extra_meta: dict[str, Any] | None = None,
    manifest_path: Path | None = None,
    start_date_override: str | None = None,
    end_date_override: str | None = None,
    baywheels_months_override: list[str] | None = None,
    is_custom_window: bool = False,
    skipped_unpublished_months: list[str] | None = None,
) -> None:
    """Validate a newly fetched staged Parquet BEFORE atomically promoting it into `data/raw/<preset>/`.

    Enforces all self-contained invariants (non-empty rows, exact string schema, zero email PII,
    strict complete ISO timestamps & calendar dates, in-window date bounds, monetary fixed-point
    grammar on parking & building permits, row-level sampling predicate compliance, PK uniqueness,
    Bay Wheels monthly caps & archive hashes, 311 carry-in validity) AND committed manifest coverage
    floors when `manifest_path` exists (preset runs). Custom date windows skip ONLY preset-specific
    fixed row floors and unpublished-month completeness checks.
    """
    src = yaml.safe_load(MANIFEST_YAML.read_text())
    if preset in src["presets"]:
        preset_cfg = src["presets"][preset]
    elif preset == "custom" or preset.startswith("custom_") or is_custom_window:
        is_custom_window = True
        preset_cfg = src["presets"]["dev"]
    else:
        raise KeyError(f"Unknown preset: {preset!r}")
    cfg = src["datasets"][name]
    is_pack = is_pack_source(cfg)
    start_date = str(start_date_override or preset_cfg["start_date"])
    end_date = str(end_date_override or preset_cfg["end_date"])
    bw_months = list(baywheels_months_override) if baywheels_months_override is not None else list(preset_cfg["baywheels_months"])
    skipped_bw = set(skipped_unpublished_months or [])
    exp_months = _expected_months(start_date, end_date)
    canonical_cols = get_raw_schema_columns(name)
    date_col = _effective_date_column(name, cfg)
    expected_sub = _expected_subsample(name, cfg, preset)

    pf_schema = pq.read_schema(parquet_path)
    if is_pack:
        _check_pack_config(name, cfg, pf_schema.names)
    if pf_schema.names != canonical_cols:
        raise RuntimeError(f"Staged schema drift on {name}: got {pf_schema.names}, expected {canonical_cols}")
    non_str = [f.name for f in pf_schema if str(f.type) not in ("string", "large_string")]
    if non_str:
        raise RuntimeError(f"Staged non-string Arrow columns on {name}: {non_str}")

    n_rows = pq.read_metadata(parquet_path).num_rows
    window_preset = "custom" if is_custom_window else preset
    if n_rows <= 0 and not empty_allowed(cfg, window_preset):
        raise RuntimeError(f"Staged Parquet for {name} has 0 rows")

    total_window_days = (date.fromisoformat(end_date) - date.fromisoformat(start_date)).days + 1
    if name == "raw_weather_daily" and not is_custom_window and n_rows != total_window_days:
        raise RuntimeError(
            f"Staged raw_weather_daily row count {n_rows} != expected window days {total_window_days} ({start_date}..{end_date})"
        )
    if name in BASELINE_DIMENSION_MIN_ROWS and n_rows < BASELINE_DIMENSION_MIN_ROWS[name]:
        raise RuntimeError(
            f"Staged {name} row count {n_rows} below baseline dimension floor {BASELINE_DIMENSION_MIN_ROWS[name]}"
        )

    scan = _scan_parquet_invariants(
        name,
        parquet_path,
        date_col,
        start_date,
        end_date,
        expected_sub,
        is_custom_window=is_custom_window,
        cfg=cfg,
    )
    if scan["email_hits"]:
        raise RuntimeError(f"Staged PII email address detected in {name}: {scan['email_hits']}")
    if scan["cast_failures"]:
        raise RuntimeError(
            f"Staged {name} has typed-column cast-loss values violating compat.sql grammar: "
            f"{_format_cast_failures(scan['cast_failures'])}"
        )
    if scan["bad_time_values"] > 0:
        raise RuntimeError(
            f"Staged {name} has {scan['bad_time_values']} malformed HH:MM:SS time values "
            f"(samples={scan['bad_time_samples']})"
        )

    if is_pack:
        if date_col is not None and n_rows > 0:
            _check_pack_dates(name, cfg, scan, start_date, end_date, is_custom_window=is_custom_window)
    elif date_col is not None:
        if scan["null_or_bad_dates"] > 0:
            raise RuntimeError(
                f"Staged {name} has {scan['null_or_bad_dates']} null/malformed timestamps or calendar dates in {date_col} "
                f"(samples={scan['bad_date_samples']})"
            )
        if scan["out_of_range_dates"] > 0:
            raise RuntimeError(
                f"Staged {name} has {scan['out_of_range_dates']} rows outside [{scan['allowed_start']}, {end_date}]"
            )
        if scan["sampling_violations"] > 0:
            raise RuntimeError(
                f"Staged {name} has {scan['sampling_violations']} rows violating subsample predicate {expected_sub!r}"
            )
        if scan["invalid_carryin_rows"] > 0:
            raise RuntimeError(
                f"Staged {name} has {scan['invalid_carryin_rows']} pre-window carry-in rows closed before {start_date}"
            )
        if not is_custom_window:
            missing_months = sorted(set(exp_months) - set(scan["populated_months"]))
            if missing_months:
                raise RuntimeError(f"Staged {name} is missing expected YYYY-MM months {missing_months}")
        else:
            # Custom date windows STILL require complete interior calendar days for raw_weather_daily
            # (allowing at most MAX_WEATHER_CUSTOM_TRAILING_LAG_DAYS of trailing publisher lag) and complete interior closed months
            # for raw_bike_trips (allowing ONLY a trailing current/unclosed month to be unpublished).
            if name == "raw_weather_daily":
                if not scan["in_window_min_date"] or not scan["in_window_max_date"]:
                    raise RuntimeError(f"Staged custom raw_weather_daily has no in-window dates for {start_date}..{end_date}")
                if scan["in_window_min_date"] != start_date:
                    raise RuntimeError(
                        f"Staged custom raw_weather_daily missing leading days: min={scan['in_window_min_date']} != start_date={start_date}"
                    )
                end_d = date.fromisoformat(end_date)
                wmax_d = date.fromisoformat(scan["in_window_max_date"])
                trailing_lag = (end_d - wmax_d).days
                if trailing_lag > MAX_WEATHER_CUSTOM_TRAILING_LAG_DAYS:
                    raise RuntimeError(
                        f"Staged custom raw_weather_daily trailing lag {trailing_lag}d exceeds {MAX_WEATHER_CUSTOM_TRAILING_LAG_DAYS}d "
                        f"(max={scan['in_window_max_date']} vs end_date={end_date})"
                    )
                expected_contiguous = (wmax_d - date.fromisoformat(start_date)).days + 1
                if scan["max_day_gap"] > 1 or scan["distinct_days"] != expected_contiguous:
                    raise RuntimeError(
                        f"Staged custom raw_weather_daily is missing interior calendar days in {start_date}..{scan['in_window_max_date']}: "
                        f"observed={scan['distinct_days']}/{expected_contiguous} days, max_day_gap={scan['max_day_gap']}"
                    )
            elif name == "raw_bike_trips":
                missing_months = sorted(set(exp_months) - set(scan["populated_months"]))
                if missing_months:
                    # Missing months are allowed ONLY if they form a contiguous trailing suffix of exp_months
                    # AND every missing month is an allowable current/unclosed calendar month.
                    trailing_slice = exp_months[-len(missing_months):]
                    if missing_months != trailing_slice or not all(
                        _is_allowable_unpublished_month(m) for m in missing_months
                    ):
                        raise RuntimeError(
                            f"Staged custom raw_bike_trips is missing closed/interior month(s) {missing_months} "
                            f"in window {start_date}..{end_date} (populated={scan['populated_months']}; "
                            f"only a trailing current/unclosed month may be omitted)"
                        )
        if name == "raw_311_cases" and scan["carry_in_rows"] <= 0:
            raise RuntimeError("Staged raw_311_cases has 0 pre-window carry-in rows (365-day lookback required)")

    if name == "raw_bike_trips":
        max_per_mo = int(preset_cfg["max_bike_rows_per_month"])
        extra_months = sorted(set(scan["all_month_rows"].keys()) - set(exp_months))
        if extra_months:
            raise RuntimeError(f"Staged raw_bike_trips has out-of-window months: {extra_months}")
        over_cap = {m: c for m, c in scan["all_month_rows"].items() if c > max_per_mo}
        if over_cap:
            raise RuntimeError(f"Staged raw_bike_trips exceeds monthly cap ({max_per_mo}): {over_cap}")
        if is_custom_window and skipped_bw:
            skipped_sorted = sorted(skipped_bw)
            if (
                not set(skipped_sorted).issubset(set(bw_months))
                or bw_months[-len(skipped_sorted):] != skipped_sorted
                or not all(_is_allowable_unpublished_month(m) for m in skipped_sorted)
            ):
                raise RuntimeError(
                    f"Staged custom raw_bike_trips skipped_unpublished_months={skipped_sorted} "
                    f"must be trailing current/unclosed month(s) of {bw_months}"
                )
        if extra_meta is not None:
            effective_bw_months = [m for m in bw_months if m not in skipped_bw] if is_custom_window else bw_months
            _validate_archive_provenance(
                extra_meta.get("archive_keys"),
                extra_meta.get("archive_sha256s"),
                effective_bw_months,
                "staged raw_bike_trips",
            )

    pk_col = cfg.get("primary_key")
    with duckdb.connect(":memory:") as con:
        if is_pack:
            _check_pack_rows(con, name, cfg, parquet_path, n_rows, window_preset)
        elif pk_col:
            dups, nulls = _check_pk_unique(con, parquet_path, pk_col)
            if nulls > 0 or dups > 0:
                raise RuntimeError(f"Staged {name} primary_key '{pk_col}' invalid: nulls={nulls}, duplicates={dups}")
        if name == "raw_parking_transactions":
            _check_parking_integrity(con, parquet_path, f"staged {name}")
        if name == "raw_building_permits":
            _check_permit_monetary_integrity(con, parquet_path, f"staged {name}")
        if name == "raw_weather_daily":
            _check_weather_measurement_completeness(
                con,
                parquet_path,
                start_date,
                end_date,
                is_custom_window=is_custom_window,
                label=f"staged {name}",
            )

    # Enforce committed manifest row/month/endpoint/carry-in coverage floors when available.
    # Never borrow dev row floors for medium. Their windows are disjoint.
    if not is_custom_window and manifest_path is not None and manifest_path.exists():
        mdoc = json.loads(manifest_path.read_text())
        expected = (mdoc.get("tables") or {}).get(name)
        if mdoc.get("preset") == preset and isinstance(expected, dict):
            min_rows = _require_strict_int(expected["min_expected_rows"], f"manifest.{name}.min_expected_rows")
            max_rows = _require_strict_int(expected["max_expected_rows"], f"manifest.{name}.max_expected_rows")
            if not (min_rows <= n_rows <= max_rows):
                raise RuntimeError(
                    f"Staged {name} row count {n_rows} outside committed manifest bounds [{min_rows}, {max_rows}] "
                    f"(likely premature short page; preserving previous snapshot)"
                )
            if is_pack:
                if date_col is not None and n_rows > 0:
                    _check_pack_date_reference(name, cfg, scan, expected, is_exact_ref=False)
            elif date_col is not None:
                min_distinct = _require_strict_int(
                    expected.get("min_expected_distinct_days", 1), f"manifest.{name}.min_expected_distinct_days"
                )
                if scan["distinct_days"] < min_distinct:
                    raise RuntimeError(
                        f"Staged {name} distinct days {scan['distinct_days']} below manifest floor {min_distinct}"
                    )
                if "max_allowed_day_gap" in expected:
                    max_gap_ceil = _require_strict_int(
                        expected["max_allowed_day_gap"], f"manifest.{name}.max_allowed_day_gap"
                    )
                    if max_gap_ceil < 1 or max_gap_ceil > MAX_ALLOWED_DAY_GAP_CEILING:
                        raise RuntimeError(
                            f"Manifest max_allowed_day_gap on {name} out of bounds: {max_gap_ceil} "
                            f"(allowed 1..{MAX_ALLOWED_DAY_GAP_CEILING})"
                        )
                    if scan["max_day_gap"] > max_gap_ceil:
                        raise RuntimeError(
                            f"Staged {name} max day gap {scan['max_day_gap']} exceeds manifest ceiling {max_gap_ceil}"
                        )
                min_mo = expected.get("min_expected_month_rows")
                if isinstance(min_mo, dict):
                    for m in exp_months:
                        if m in min_mo and scan["in_window_month_rows"].get(m, 0) < _require_strict_int(
                            min_mo[m], f"manifest.{name}.min_expected_month_rows[{m}]"
                        ):
                            raise RuntimeError(
                                f"Staged {name} month {m} rows {scan['in_window_month_rows'].get(m, 0)} < floor {min_mo[m]}"
                            )
                ref_in_min = expected.get("in_window_min_date") or expected.get("min_date")
                ref_max = expected.get("max_date")
                drift_cap = 0 if name == "raw_weather_daily" else MAX_INTERNET_ENDPOINT_DRIFT_DAYS
                if ref_in_min and scan["in_window_min_date"]:
                    d_drift = abs((date.fromisoformat(scan["in_window_min_date"]) - date.fromisoformat(ref_in_min)).days)
                    if d_drift > drift_cap:
                        raise RuntimeError(
                            f"Staged {name} start-date drift {scan['in_window_min_date']} vs {ref_in_min} ({d_drift}d > {drift_cap}d)"
                        )
                if ref_max and scan["max_date"]:
                    d_drift = abs((date.fromisoformat(scan["max_date"]) - date.fromisoformat(ref_max)).days)
                    if d_drift > drift_cap:
                        raise RuntimeError(
                            f"Staged {name} end-date drift {scan['max_date']} vs {ref_max} ({d_drift}d > {drift_cap}d)"
                        )
                if name == "raw_311_cases" and "min_expected_carry_in_rows" in expected:
                    min_ci = _require_strict_int(
                        expected["min_expected_carry_in_rows"], f"manifest.{name}.min_expected_carry_in_rows"
                    )
                    if scan["carry_in_rows"] < min_ci:
                        raise RuntimeError(
                            f"Staged raw_311_cases carry_in_rows {scan['carry_in_rows']} < floor {min_ci}"
                        )


def _check_receipt_entry(
    name: str,
    cfg: dict[str, Any],
    rmeta: Any,
    preset: str,
    preset_cfg: dict[str, Any],
    *,
    actual_sha: str,
    n_rows: int,
    receipt_name: str,
) -> None:
    """Require the fetch receipt to describe exactly this file and the current source configuration."""
    r_sha = rmeta.get("sha256") if isinstance(rmeta, dict) else None
    if not isinstance(r_sha, str) or not _SHA256_HEX_RE.fullmatch(r_sha):
        raise RuntimeError(f"Local receipt missing or malformed 64-hex sha256 for {name}: {r_sha!r}")
    if rmeta.get("truncated"):
        raise RuntimeError(f"Local receipt marks {name} as truncated")
    for fp_k, fp_v in build_table_fingerprint(name, cfg, preset, preset_cfg).items():
        if rmeta.get(fp_k) != fp_v:
            raise RuntimeError(
                f"Local receipt provenance mismatch on {name}.{fp_k}: receipt={rmeta.get(fp_k)!r} != expected={fp_v!r}"
            )
    if r_sha != actual_sha:
        raise RuntimeError(
            f"Local receipt SHA-256 mismatch on {name}: disk={actual_sha[:16]}.. != receipt={r_sha[:16]}.."
        )
    r_rows = _require_strict_int(rmeta.get("rows"), f"local-receipt.{name}.rows")
    if r_rows != n_rows:
        raise RuntimeError(f"Local receipt row-count mismatch on {name}: disk={n_rows} != receipt={r_rows}")
    if not has_source_file_digests(cfg, rmeta):
        raise RuntimeError(f"Local receipt has no valid source_files digests for {name}; fetch it again")
    if name == "raw_bike_trips":
        _validate_archive_provenance(
            rmeta.get("archive_keys"),
            rmeta.get("archive_sha256s"),
            preset_cfg["baywheels_months"],
            f"local-receipt({receipt_name})",
        )
        if not isinstance(rmeta.get("capped"), bool):
            raise RuntimeError(f"Local receipt raw_bike_trips.capped must be a strict bool, got {rmeta.get('capped')!r}")
        r_deduped = _require_strict_int(rmeta.get("deduped_rows"), "local-receipt.raw_bike_trips.deduped_rows")
        if r_deduped < 0:
            raise RuntimeError(f"Local receipt raw_bike_trips.deduped_rows must be >= 0, got {r_deduped}")


def build_snapshot_manifest(preset: str, raw_dir: Path) -> dict[str, Any]:
    src = yaml.safe_load(MANIFEST_YAML.read_text())
    preset_cfg = src["presets"][preset]
    datasets = src["datasets"]
    start_date = preset_cfg["start_date"]
    end_date = preset_cfg["end_date"]
    exp_months = _expected_months(start_date, end_date)
    total_window_days = (date.fromisoformat(end_date) - date.fromisoformat(start_date)).days + 1

    receipt_path = raw_dir / "_fetch_receipt.json"
    if not receipt_path.exists():
        raise FileNotFoundError(f"Missing {receipt_path}. A pin records where each file came from; fetch it first.")
    receipt_tables: dict[str, Any] = json.loads(receipt_path.read_text()).get("tables") or {}
    check_bart_archives(datasets, receipt_tables, datasets)

    tables: dict[str, Any] = {}
    with duckdb.connect(":memory:") as con:
        for name, cfg in datasets.items():
            p = raw_dir / f"{name}.parquet"
            if not p.exists():
                raise FileNotFoundError(f"Missing raw Parquet {p}. Run fetch_raw.py --preset {preset} first.")
            cols = get_raw_schema_columns(name)
            is_pack = is_pack_source(cfg)
            pf_schema = pq.read_schema(p)
            if is_pack:
                _check_pack_config(name, cfg, pf_schema.names)
            if pf_schema.names != cols:
                raise ValueError(f"Schema mismatch on {name}: disk={pf_schema.names} vs expected={cols}")
            non_str = [f.name for f in pf_schema if str(f.type) not in ("string", "large_string")]
            if non_str:
                raise ValueError(f"Non-string Arrow columns on {name}: {non_str}")
            n_rows = pq.read_metadata(p).num_rows
            if n_rows <= 0 and not empty_allowed(cfg, preset):
                raise ValueError(f"Table {name} has 0 rows in {p}")
            sha = sha256_file(p)
            rmeta = receipt_tables.get(name)
            _check_receipt_entry(
                name, cfg, rmeta, preset, preset_cfg, actual_sha=sha, n_rows=n_rows, receipt_name=receipt_path.name
            )

            date_col = _effective_date_column(name, cfg)
            sub = _expected_subsample(name, cfg, preset)
            scan = _scan_parquet_invariants(
                name,
                p,
                date_col,
                start_date,
                end_date,
                sub,
                cfg=cfg,
            )
            if scan["email_hits"]:
                raise ValueError(
                    f"PII email check failed while building manifest for {name}: columns={scan['email_hits']}"
                )
            if scan["cast_failures"]:
                raise ValueError(
                    f"Typed-column cast-loss check failed while building manifest for {name}: "
                    f"{_format_cast_failures(scan['cast_failures'])}"
                )

            pk_col = cfg.get("primary_key")
            if is_pack:
                _check_pack_rows(con, name, cfg, p, n_rows, preset)
            elif pk_col:
                dups, nulls = _check_pk_unique(con, p, pk_col)
                if nulls > 0 or dups > 0:
                    raise ValueError(f"{name} primary_key '{pk_col}' invalid: nulls={nulls}, duplicates={dups}")
            if name == "raw_parking_transactions":
                _check_parking_integrity(con, p, name)
            if name == "raw_building_permits":
                _check_permit_monetary_integrity(con, p, name)
            if name == "raw_weather_daily":
                _check_weather_measurement_completeness(
                    con, p, start_date, end_date, is_custom_window=False, label=name
                )
            if scan["bad_time_values"] > 0:
                raise ValueError(
                    f"{name} has {scan['bad_time_values']} malformed HH:MM:SS time values (samples={scan['bad_time_samples']})"
                )

            if name == "raw_weather_daily":
                min_rows = total_window_days
                max_rows = total_window_days
            elif name == "raw_bike_trips":
                min_rows = max(1, int(n_rows * 0.85))
                max_rows = len(preset_cfg["baywheels_months"]) * int(preset_cfg["max_bike_rows_per_month"])
            else:
                min_rows = max(1 if n_rows else 0, int(n_rows * 0.85))
                projected_rows = _projected_rows(cfg, n_rows, len(scan["populated_months"]), len(exp_months))
                max_rows = max(projected_rows + 10, int(projected_rows * 1.25))

            entry: dict[str, Any] = {
                "kind": cfg["kind"],
                "source_url": cfg.get("url") or cfg.get("bucket_url"),
                "dataset_id": cfg.get("dataset_id"),
                "license": cfg["license"],
                "category": cfg["category"],
                "primary_key": pk_col,
                "date_column": date_col,
                "subsample_clause": sub,
                "columns": cols,
                "schema_sha256": _schema_sha256(cols),
                "reference_rows": n_rows,
                "min_expected_rows": min_rows,
                "max_expected_rows": max_rows,
                "reference_sha256": sha,
            }
            if cfg["kind"] in SOURCE_FILE_KINDS:
                entry["source_files"] = rmeta["source_files"]
                if rmeta.get("unpublished_months"):
                    entry["unpublished_months"] = rmeta["unpublished_months"]

            if is_pack:
                entry["cadence"] = cfg["cadence"]
                entry["fingerprint"] = build_table_fingerprint(name, cfg, preset, preset_cfg)
                if date_col is not None and n_rows > 0:
                    _check_pack_dates(name, cfg, scan, start_date, end_date)
                    entry.update(_pack_date_entry(cfg, {**scan, "reference_month_rows": scan["in_window_month_rows"]}))
            elif date_col is not None:
                if scan["null_or_bad_dates"] > 0:
                    raise ValueError(
                        f"{name} has {scan['null_or_bad_dates']} null/malformed calendar dates in {date_col} "
                        f"(samples={scan['bad_date_samples']})"
                    )
                if scan["out_of_range_dates"] > 0:
                    raise ValueError(
                        f"{name} has dates outside [{scan['allowed_start']}, {end_date}]: "
                        f"min={scan['min_date']} max={scan['max_date']}"
                    )
                if scan["sampling_violations"] > 0:
                    raise ValueError(
                        f"{name} has {scan['sampling_violations']} rows violating subsample_clause {sub!r}"
                    )
                if scan["invalid_carryin_rows"] > 0:
                    raise ValueError(
                        f"{name} has {scan['invalid_carryin_rows']} pre-window rows already closed before {start_date}"
                    )
                missing_months = sorted(set(exp_months) - set(scan["populated_months"]))
                if missing_months:
                    raise ValueError(f"{name} is missing expected YYYY-MM months: {missing_months}")

                distinct_days = int(scan["distinct_days"])
                max_day_gap = int(scan["max_day_gap"])
                if name == "raw_weather_daily":
                    min_distinct = total_window_days
                    max_allowed_gap = 1
                    min_month_rows = dict(scan["in_window_month_rows"])
                else:
                    min_distinct = max(1, int(distinct_days * (0.95 if distinct_days >= int(total_window_days * 0.90) else 0.90)))
                    max_allowed_gap = max(3, max_day_gap + 2)
                    min_month_rows = {
                        m: max(1, int(cnt * 0.75))
                        for m, cnt in scan["in_window_month_rows"].items()
                    }

                entry["min_date"] = scan["min_date"]
                entry["max_date"] = scan["max_date"]
                entry["in_window_min_date"] = scan["in_window_min_date"]
                entry["in_window_max_date"] = scan["in_window_max_date"]
                entry["distinct_days"] = distinct_days
                entry["min_expected_distinct_days"] = min_distinct
                entry["max_day_gap"] = max_day_gap
                entry["max_allowed_day_gap"] = max_allowed_gap
                entry["expected_months"] = exp_months
                entry["reference_month_rows"] = scan["in_window_month_rows"]
                entry["min_expected_month_rows"] = min_month_rows

                if name == "raw_311_cases":
                    ci_rows = int(scan["carry_in_rows"])
                    if ci_rows <= 0:
                        raise ValueError("raw_311_cases has 0 pre-window carry-in rows; refusing to write manifest")
                    entry["carryin_days"] = 365
                    entry["carry_in_rows"] = ci_rows
                    entry["min_expected_carry_in_rows"] = max(1, int(ci_rows * 0.85))

            if name == "raw_bike_trips":
                max_per_mo = int(preset_cfg["max_bike_rows_per_month"])
                extra_months = sorted(set(scan["all_month_rows"].keys()) - set(exp_months))
                if extra_months:
                    raise ValueError(f"raw_bike_trips has out-of-window months: {extra_months}")
                over_cap = {m: c for m, c in scan["all_month_rows"].items() if c > max_per_mo}
                if over_cap:
                    raise ValueError(f"raw_bike_trips violates monthly cap ({max_per_mo}): {over_cap}")
                entry["max_bike_rows_per_month"] = max_per_mo
                entry["capped"] = rmeta["capped"]
                entry["deduped_rows"] = rmeta["deduped_rows"]
                entry["archive_keys"] = rmeta["archive_keys"]
                entry["archive_sha256s"] = rmeta["archive_sha256s"]

            tables[name] = entry

    return {
        "schema_version": 3,
        "project": "sf_civic",
        "preset": preset,
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "distribution_model": "direct_internet_urls_with_local_sha256_verification",
        "window": {
            "start_date": start_date,
            "end_date": end_date,
            "baywheels_months": preset_cfg["baywheels_months"],
        },
        "tables": tables,
    }


def verify_snapshot(
    manifest_path: Path,
    raw_dir: Path,
    mode: str,
    expected_preset: str,
    *,
    selected_tables: list[str] | None = None,
) -> None:
    manifest = json.loads(manifest_path.read_text())
    schema_ver = _require_strict_int(manifest.get("schema_version"), f"manifest({manifest_path.name}).schema_version")
    if schema_ver != 3:
        raise RuntimeError(
            f"Unsupported snapshot manifest schema_version={schema_ver} in {manifest_path} (expected exact schema_version=3)"
        )
    if manifest.get("preset") != expected_preset:
        raise RuntimeError(
            f"Snapshot preset mismatch: requested --preset {expected_preset} but {manifest_path} is for preset={manifest.get('preset')}"
        )

    src = yaml.safe_load(MANIFEST_YAML.read_text())
    preset_cfg = src["presets"][expected_preset]
    src_datasets = src["datasets"]

    expected_window = {
        "start_date": preset_cfg["start_date"],
        "end_date": preset_cfg["end_date"],
        "baywheels_months": preset_cfg["baywheels_months"],
    }
    if manifest.get("window") != expected_window:
        raise RuntimeError(
            f"Snapshot window mismatch vs sources_manifest.yml: manifest={manifest.get('window')} != expected={expected_window}"
        )

    start_date = preset_cfg["start_date"]
    end_date = preset_cfg["end_date"]
    exp_months = _expected_months(start_date, end_date)
    total_window_days = (date.fromisoformat(end_date) - date.fromisoformat(start_date)).days + 1

    tables = manifest.get("tables") or {}
    table_diff = set(tables.keys()) ^ set(src_datasets.keys())
    if selected_tables is not None:
        # A light suite still verifies while another pack is registered but not yet in the committed manifest.
        table_diff -= {n for n, c in src_datasets.items() if is_pack_source(c) and n not in selected_tables}
    if table_diff:
        raise RuntimeError(f"Snapshot table set mismatch vs sources_manifest.yml: diff={table_diff}")

    if selected_tables is not None:
        if not selected_tables:
            raise RuntimeError("--tables cannot be empty")
        unknown = [t for t in selected_tables if t not in src_datasets]
        if unknown:
            raise RuntimeError(f"Unknown table(s) in --tables: {unknown}")
        target_names = list(dict.fromkeys(selected_tables))
    else:
        target_names = list(tables.keys())

    receipt_path = raw_dir / "_fetch_receipt.json"
    local_receipt: dict[str, Any] | None = None
    local_receipt_tables: dict[str, Any] = {}
    if receipt_path.exists():
        try:
            local_receipt = json.loads(receipt_path.read_text())
            local_receipt_tables = local_receipt.get("tables") or {}
        except Exception as exc:
            if mode in ("local-receipt", "strict-sha256"):
                raise RuntimeError(f"Malformed local receipt {receipt_path}: {exc}") from exc
    if mode in ("local-receipt", "strict-sha256"):
        if local_receipt is None:
            raise RuntimeError(f"mode={mode} requires {receipt_path} (missing)")
        if local_receipt.get("preset") != expected_preset:
            raise RuntimeError(
                f"Local receipt preset mismatch: {receipt_path} has preset={local_receipt.get('preset')}, expected={expected_preset}"
            )
        if local_receipt.get("start_date") != start_date or local_receipt.get("end_date") != end_date:
            raise RuntimeError(
                f"Local receipt window mismatch: {local_receipt.get('start_date')}..{local_receipt.get('end_date')} != {start_date}..{end_date}"
            )

    sha_matches = 0
    receipt_matches = 0
    total_email_hits = 0
    hash_drift_mismatches: list[str] = []
    check_bart_archives(src_datasets, tables, target_names)
    check_bart_archives(src_datasets, local_receipt_tables, target_names)

    with duckdb.connect(":memory:") as con:
        for name in target_names:
            expected = tables[name]
            if not isinstance(expected, dict):
                raise RuntimeError(f"Manifest entry for {name} must be an object, got {type(expected).__name__}")
            ref_sha = expected.get("reference_sha256")
            if not isinstance(ref_sha, str) or not _SHA256_HEX_RE.fullmatch(ref_sha):
                raise RuntimeError(
                    f"Manifest reference_sha256 on {name} is malformed (expected 64 lowercase hex chars): {ref_sha!r}"
                )
            cfg = src_datasets[name]
            is_pack = is_pack_source(cfg)
            expected_url = cfg.get("url") or cfg.get("bucket_url")
            expected_date_col = _effective_date_column(name, cfg)
            expected_sub = _expected_subsample(name, cfg, expected_preset)
            canonical_cols = get_raw_schema_columns(name)
            canonical_schema_sha = _schema_sha256(canonical_cols)

            # Cross-check manifest provenance fields against sources_manifest.yml + fetch_raw.py (reject forged manifests!)
            if expected.get("kind") != cfg["kind"]:
                raise RuntimeError(f"Manifest kind drift on {name}: {expected.get('kind')} != {cfg['kind']}")
            if expected.get("source_url") != expected_url:
                raise RuntimeError(f"Manifest source_url drift on {name}: {expected.get('source_url')} != {expected_url}")
            if expected.get("dataset_id") != cfg.get("dataset_id"):
                raise RuntimeError(f"Manifest dataset_id drift on {name}: {expected.get('dataset_id')} != {cfg.get('dataset_id')}")
            if expected.get("license") != cfg["license"]:
                raise RuntimeError(f"Manifest license drift on {name}: {expected.get('license')} != {cfg['license']}")
            if expected.get("category") != cfg["category"]:
                raise RuntimeError(f"Manifest category drift on {name}: {expected.get('category')} != {cfg['category']}")
            if "primary_key" not in expected:
                raise RuntimeError(f"Manifest entry for {name} is missing required primary_key field")
            if expected["primary_key"] != cfg.get("primary_key"):
                raise RuntimeError(f"Manifest primary_key drift on {name}: {expected.get('primary_key')!r} != {cfg.get('primary_key')!r}")
            if not is_pack and cfg.get("primary_key") is not None and (
                not isinstance(expected["primary_key"], str) or not expected["primary_key"].strip()
            ):
                raise RuntimeError(f"Manifest primary_key must be a non-empty string on {name}: {expected['primary_key']!r}")
            if expected.get("date_column") != expected_date_col:
                raise RuntimeError(f"Manifest date_column drift on {name}: {expected.get('date_column')} != {expected_date_col}")
            if expected.get("subsample_clause") != expected_sub:
                raise RuntimeError(
                    f"Manifest subsample_clause drift on {name}: {expected.get('subsample_clause')} != {expected_sub}"
                )
            if expected.get("columns") != canonical_cols:
                raise RuntimeError(f"Manifest columns drift vs fetch_raw.py on {name}")
            if expected.get("schema_sha256") != canonical_schema_sha:
                raise RuntimeError(f"Manifest schema_sha256 drift vs fetch_raw.py on {name}")

            if is_pack:
                if expected.get("cadence") != cfg.get("cadence"):
                    raise RuntimeError(f"Manifest cadence drift on {name}: {expected.get('cadence')} != {cfg.get('cadence')}")
                if expected.get("fingerprint") != build_table_fingerprint(name, cfg, expected_preset, preset_cfg):
                    raise RuntimeError(f"Manifest fingerprint drift on {name}: refetch, then regenerate with --write")

            ref_rows = _require_strict_int(expected.get("reference_rows"), f"manifest.{name}.reference_rows")
            min_rows = _require_strict_int(expected.get("min_expected_rows"), f"manifest.{name}.min_expected_rows")
            if "max_expected_rows" not in expected:
                raise RuntimeError(f"Manifest entry for {name} is missing max_expected_rows (regenerate with --write)")
            max_rows = _require_strict_int(expected.get("max_expected_rows"), f"manifest.{name}.max_expected_rows")
            lowest = 0 if ref_rows == 0 and empty_allowed(cfg, expected_preset) else 1
            if not (lowest <= min_rows <= ref_rows <= max_rows):
                raise RuntimeError(
                    f"Manifest row bounds invalid on {name}: min={min_rows}, ref={ref_rows}, max={max_rows}"
                )
            if name == "raw_weather_daily":
                if not (min_rows == ref_rows == max_rows == total_window_days):
                    raise RuntimeError(
                        f"Manifest raw_weather_daily row bounds must equal {total_window_days} days: "
                        f"min={min_rows}, ref={ref_rows}, max={max_rows}"
                    )
            else:
                sane_min_floor = max(lowest, int(ref_rows * 0.75))
                if min_rows < sane_min_floor:
                    raise RuntimeError(
                        f"Manifest min_expected_rows floor on {name} is unrealistically weak: "
                        f"min={min_rows} < 75% of reference_rows ({sane_min_floor})"
                    )
                projected_rows = _projected_rows(cfg, ref_rows, len(expected.get("reference_month_rows") or {}), len(exp_months))
                sane_max_ceil = (
                    len(preset_cfg["baywheels_months"]) * int(preset_cfg["max_bike_rows_per_month"])
                    if name == "raw_bike_trips"
                    else max(projected_rows + 50, int(projected_rows * 1.35))
                )
                if max_rows > sane_max_ceil:
                    raise RuntimeError(
                        f"Manifest max_expected_rows ceiling on {name} is unrealistically loose: "
                        f"max={max_rows} > {sane_max_ceil}"
                    )
            if name in BASELINE_DIMENSION_MIN_ROWS and min_rows < int(BASELINE_DIMENSION_MIN_ROWS[name] * 0.80):
                raise RuntimeError(
                    f"Manifest min_expected_rows on {name} ({min_rows}) violates baseline SF dimension floor "
                    f"({BASELINE_DIMENSION_MIN_ROWS[name]})"
                )

            p = raw_dir / f"{name}.parquet"
            if not p.exists():
                raise RuntimeError(f"Missing Parquet for {name}: {p}")
            pf_schema = pq.read_schema(p)
            actual_cols = pf_schema.names
            if is_pack:
                _check_pack_config(name, cfg, actual_cols)
            if actual_cols != canonical_cols:
                raise RuntimeError(f"Column schema drift on {name}: got {actual_cols}, expected {canonical_cols}")
            non_str = [f.name for f in pf_schema if str(f.type) not in ("string", "large_string")]
            if non_str:
                raise RuntimeError(f"Unexpected non-string Arrow column types on {name}: {non_str}")
            if _schema_sha256(actual_cols) != canonical_schema_sha:
                raise RuntimeError(f"Schema hash mismatch on {name}")

            n_rows = pq.read_metadata(p).num_rows
            if n_rows <= 0 and not empty_allowed(cfg, expected_preset):
                raise RuntimeError(f"Parquet {name} has 0 rows")
            if n_rows < min_rows:
                raise RuntimeError(f"Row count below floor on {name}: got {n_rows}, min={min_rows}")
            if n_rows > max_rows:
                raise RuntimeError(f"Row count above ceiling on {name}: got {n_rows}, max={max_rows}")

            # Streaming email PII scan + strict complete timestamps/dates + per-month counts + sampling predicate + carry-in
            scan = _scan_parquet_invariants(
                name,
                p,
                expected_date_col,
                start_date,
                end_date,
                expected_sub,
                cfg=cfg,
            )
            if scan["email_hits"]:
                total_email_hits += sum(scan["email_hits"].values())
                raise RuntimeError(
                    f"PII email address detected in {name}: {scan['email_hits']} (zero personal emails allowed)"
                )
            if scan["cast_failures"]:
                raise RuntimeError(
                    f"{name} has typed-column cast-loss values violating compat.sql grammar: "
                    f"{_format_cast_failures(scan['cast_failures'])}"
                )
            if scan["bad_time_values"] > 0:
                raise RuntimeError(
                    f"{name} has {scan['bad_time_values']} malformed HH:MM:SS time values "
                    f"(samples={scan['bad_time_samples']})"
                )

            actual_sha = sha256_file(p)
            is_exact_ref = actual_sha == expected["reference_sha256"]
            if is_exact_ref and n_rows != ref_rows:
                raise RuntimeError(
                    f"Exact reference_rows mismatch on {name} despite matching SHA-256: "
                    f"disk={n_rows} != manifest reference_rows={ref_rows}"
                )

            if is_pack:
                if expected_date_col is not None and n_rows > 0:
                    _check_pack_dates(name, cfg, scan, start_date, end_date)
                    _check_pack_date_reference(name, cfg, scan, expected, is_exact_ref=is_exact_ref)
            elif expected_date_col is not None:
                # Validate manifest date/month/carry-in metadata fields are present and internally consistent
                if expected.get("expected_months") != exp_months:
                    raise RuntimeError(
                        f"Manifest expected_months drift on {name}: {expected.get('expected_months')} != {exp_months}"
                    )
                for req_k in (
                    "min_date",
                    "max_date",
                    "in_window_min_date",
                    "in_window_max_date",
                    "distinct_days",
                    "min_expected_distinct_days",
                    "max_day_gap",
                    "max_allowed_day_gap",
                    "reference_month_rows",
                    "min_expected_month_rows",
                ):
                    if req_k not in expected:
                        raise RuntimeError(f"Manifest entry for {name} is missing {req_k} (regenerate with --write)")

                exp_min_d = _parse_strict_iso_date(expected["min_date"])
                exp_max_d = _parse_strict_iso_date(expected["max_date"])
                exp_in_min_d = _parse_strict_iso_date(expected["in_window_min_date"])
                exp_in_max_d = _parse_strict_iso_date(expected["in_window_max_date"])
                if not (exp_min_d and exp_max_d and exp_in_min_d and exp_in_max_d):
                    raise RuntimeError(f"Manifest has invalid calendar dates on {name}")
                allowed_start_d = date.fromisoformat(scan["allowed_start"])
                start_d = date.fromisoformat(start_date)
                end_d = date.fromisoformat(end_date)
                if not (allowed_start_d <= exp_min_d <= exp_in_min_d <= exp_in_max_d <= exp_max_d <= end_d):
                    raise RuntimeError(f"Manifest date ordering/bounds invalid on {name}")
                if not (start_d <= exp_in_min_d <= exp_in_max_d <= end_d):
                    raise RuntimeError(f"Manifest in_window date bounds invalid on {name}")

                ref_month_rows = expected["reference_month_rows"]
                min_month_rows = expected["min_expected_month_rows"]
                if not isinstance(ref_month_rows, dict) or set(ref_month_rows.keys()) != set(exp_months):
                    raise RuntimeError(f"Manifest reference_month_rows keys mismatch on {name}")
                if not isinstance(min_month_rows, dict) or set(min_month_rows.keys()) != set(exp_months):
                    raise RuntimeError(f"Manifest min_expected_month_rows keys mismatch on {name}")
                for m in exp_months:
                    rm_v = _require_strict_int(ref_month_rows[m], f"manifest.{name}.reference_month_rows[{m}]")
                    mm_v = _require_strict_int(min_month_rows[m], f"manifest.{name}.min_expected_month_rows[{m}]")
                    if not (1 <= mm_v <= rm_v):
                        raise RuntimeError(f"Manifest month bounds invalid on {name}[{m}]: min={mm_v}, ref={rm_v}")
                    sane_mo_floor = rm_v if name == "raw_weather_daily" else max(1, int(rm_v * 0.65))
                    if mm_v < sane_mo_floor:
                        raise RuntimeError(
                            f"Manifest min_expected_month_rows on {name}[{m}] is unrealistically weak: "
                            f"min={mm_v} < {sane_mo_floor} (ref={rm_v})"
                        )

                min_distinct = _require_strict_int(expected["min_expected_distinct_days"], f"manifest.{name}.min_expected_distinct_days")
                ref_distinct = _require_strict_int(expected["distinct_days"], f"manifest.{name}.distinct_days")
                if not (1 <= min_distinct <= ref_distinct <= total_window_days):
                    raise RuntimeError(f"Invalid distinct_days bounds on {name}: min={min_distinct}, ref={ref_distinct}")
                sane_distinct_floor = total_window_days if name == "raw_weather_daily" else max(1, int(ref_distinct * 0.80))
                if min_distinct < sane_distinct_floor:
                    raise RuntimeError(
                        f"Manifest min_expected_distinct_days on {name} is unrealistically weak: "
                        f"min={min_distinct} < {sane_distinct_floor} (ref={ref_distinct})"
                    )
                ref_max_gap = _require_strict_int(expected["max_day_gap"], f"manifest.{name}.max_day_gap")
                max_allowed_gap = _require_strict_int(expected["max_allowed_day_gap"], f"manifest.{name}.max_allowed_day_gap")
                if (
                    max_allowed_gap < 1
                    or ref_max_gap < 0
                    or max_allowed_gap < ref_max_gap
                    or max_allowed_gap > MAX_ALLOWED_DAY_GAP_CEILING
                ):
                    raise RuntimeError(
                        f"Invalid day gap bounds on {name}: max_day_gap={ref_max_gap}, "
                        f"max_allowed_day_gap={max_allowed_gap} (allowed ceiling <= {MAX_ALLOWED_DAY_GAP_CEILING})"
                    )

                # Actual Parquet checks
                if scan["null_or_bad_dates"] > 0:
                    raise RuntimeError(
                        f"{name} has {scan['null_or_bad_dates']} null/malformed timestamps or calendar dates in {expected_date_col} "
                        f"(samples={scan['bad_date_samples']})"
                    )
                if scan["out_of_range_dates"] > 0:
                    raise RuntimeError(
                        f"{name} has {scan['out_of_range_dates']} rows outside [{scan['allowed_start']}, {end_date}]: "
                        f"min={scan['min_date']} max={scan['max_date']}"
                    )
                if scan["sampling_violations"] > 0:
                    raise RuntimeError(
                        f"{name} has {scan['sampling_violations']} rows violating subsample predicate {expected_sub!r}"
                    )
                if scan["invalid_carryin_rows"] > 0:
                    raise RuntimeError(
                        f"{name} has {scan['invalid_carryin_rows']} pre-window carry-in rows already closed before {start_date}"
                    )
                missing_months = sorted(set(exp_months) - set(scan["populated_months"]))
                if missing_months:
                    raise RuntimeError(
                        f"{name} is missing expected YYYY-MM months {missing_months} (populated={scan['populated_months']})"
                    )
                for m in exp_months:
                    actual_m_cnt = scan["in_window_month_rows"].get(m, 0)
                    floor_m_cnt = int(min_month_rows[m])
                    if actual_m_cnt < floor_m_cnt:
                        raise RuntimeError(
                            f"{name} month {m} row count below floor: got {actual_m_cnt}, min={floor_m_cnt}"
                        )
                if scan["distinct_days"] < min_distinct:
                    raise RuntimeError(
                        f"{name} distinct in-window days below floor: got {scan['distinct_days']}, min={min_distinct}"
                    )
                if scan["max_day_gap"] > max_allowed_gap:
                    raise RuntimeError(
                        f"{name} max in-window day gap {scan['max_day_gap']} exceeds ceiling {max_allowed_gap}"
                    )

                # Endpoint drift & forged-metadata parity check
                act_min_d = date.fromisoformat(scan["min_date"])
                act_max_d = date.fromisoformat(scan["max_date"])
                act_in_min_d = date.fromisoformat(scan["in_window_min_date"])
                act_in_max_d = date.fromisoformat(scan["in_window_max_date"])

                if is_exact_ref:
                    # Reject forged manifest metadata when strict-sha256 OR when SHA-256 matches reference!
                    if (
                        scan["min_date"] != expected["min_date"]
                        or scan["max_date"] != expected["max_date"]
                        or scan["in_window_min_date"] != expected["in_window_min_date"]
                        or scan["in_window_max_date"] != expected["in_window_max_date"]
                    ):
                        raise RuntimeError(
                            f"Exact date metadata mismatch on {name}: "
                            f"disk=({scan['min_date']}, {scan['in_window_min_date']}..{scan['in_window_max_date']}, {scan['max_date']}) != "
                            f"manifest=({expected['min_date']}, {expected['in_window_min_date']}..{expected['in_window_max_date']}, {expected['max_date']})"
                        )
                    if scan["distinct_days"] != ref_distinct:
                        raise RuntimeError(
                            f"Exact distinct_days mismatch on {name}: disk={scan['distinct_days']} != manifest={ref_distinct}"
                        )
                    if scan["max_day_gap"] != int(expected["max_day_gap"]):
                        raise RuntimeError(
                            f"Exact max_day_gap mismatch on {name}: disk={scan['max_day_gap']} != manifest={expected['max_day_gap']}"
                        )
                    if scan["in_window_month_rows"] != {m: int(v) for m, v in ref_month_rows.items()}:
                        raise RuntimeError(
                            f"Exact per-month row counts mismatch on {name}: disk={scan['in_window_month_rows']} != manifest={ref_month_rows}"
                        )
                else:
                    drift_cap = 0 if name == "raw_weather_daily" else MAX_INTERNET_ENDPOINT_DRIFT_DAYS
                    start_drift = abs((act_in_min_d - exp_in_min_d).days)
                    end_drift = abs((act_in_max_d - exp_in_max_d).days)
                    overall_end_drift = abs((act_max_d - exp_max_d).days)
                    if start_drift > drift_cap:
                        raise RuntimeError(
                            f"{name} in-window start date drift {scan['in_window_min_date']} vs manifest "
                            f"{expected['in_window_min_date']} ({start_drift}d > {drift_cap}d)"
                        )
                    if end_drift > drift_cap or overall_end_drift > drift_cap:
                        raise RuntimeError(
                            f"{name} end date drift {scan['max_date']} vs manifest "
                            f"{expected['max_date']} ({max(end_drift, overall_end_drift)}d > {drift_cap}d)"
                        )
                    if name != "raw_311_cases":
                        min_drift = abs((act_min_d - exp_min_d).days)
                        if min_drift > drift_cap:
                            raise RuntimeError(
                                f"{name} min_date drift {scan['min_date']} vs manifest {expected['min_date']} ({min_drift}d > {drift_cap}d)"
                            )

                # Mandatory 311 pre-window carry-in coverage + manifest consistency
                if name == "raw_311_cases":
                    if _require_strict_int(expected.get("carryin_days"), "manifest.raw_311_cases.carryin_days") != 365:
                        raise RuntimeError(f"Manifest carryin_days drift on raw_311_cases: {expected.get('carryin_days')} != 365")
                    if "carry_in_rows" not in expected or "min_expected_carry_in_rows" not in expected:
                        raise RuntimeError("Manifest raw_311_cases missing carry_in_rows / min_expected_carry_in_rows")
                    ref_ci = _require_strict_int(expected["carry_in_rows"], "manifest.raw_311_cases.carry_in_rows")
                    min_ci = _require_strict_int(expected["min_expected_carry_in_rows"], "manifest.raw_311_cases.min_expected_carry_in_rows")
                    if not (1 <= min_ci <= ref_ci < ref_rows):
                        raise RuntimeError(f"Manifest raw_311_cases carry-in bounds invalid: min={min_ci}, ref={ref_ci}, total={ref_rows}")
                    if min_ci < max(1, int(ref_ci * 0.75)):
                        raise RuntimeError(
                            f"Manifest raw_311_cases min_expected_carry_in_rows={min_ci} is unrealistically weak (< 75% of {ref_ci})"
                        )
                    if sum(int(v) for v in ref_month_rows.values()) + ref_ci != ref_rows:
                        raise RuntimeError("Manifest raw_311_cases reference_month_rows + carry_in_rows != reference_rows")
                    if scan["carry_in_rows"] < min_ci:
                        raise RuntimeError(
                            f"raw_311_cases pre-window carry-in rows below floor: got {scan['carry_in_rows']}, min={min_ci}"
                        )
                    if is_exact_ref and scan["carry_in_rows"] != ref_ci:
                        raise RuntimeError(
                            f"Exact carry_in_rows mismatch on raw_311_cases: disk={scan['carry_in_rows']} != manifest={ref_ci}"
                        )
                else:
                    if sum(int(v) for v in ref_month_rows.values()) != ref_rows:
                        raise RuntimeError(f"Manifest {name} sum(reference_month_rows) != reference_rows")

            # Enforce monthly bike cap, strict capped/deduped_rows metadata & archive provenance
            if name == "raw_bike_trips":
                max_per_mo = int(preset_cfg["max_bike_rows_per_month"])
                if _require_strict_int(expected.get("max_bike_rows_per_month"), "manifest.raw_bike_trips.max_bike_rows_per_month") != max_per_mo:
                    raise RuntimeError(
                        f"Manifest max_bike_rows_per_month drift: {expected.get('max_bike_rows_per_month')} != {max_per_mo}"
                    )
                if "capped" not in expected or not isinstance(expected["capped"], bool):
                    raise RuntimeError(
                        f"Manifest raw_bike_trips.capped must be a strict bool, got {expected.get('capped')!r}"
                    )
                manifest_deduped = _require_strict_int(
                    expected.get("deduped_rows"), "manifest.raw_bike_trips.deduped_rows"
                )
                if manifest_deduped < 0:
                    raise RuntimeError(f"Manifest raw_bike_trips.deduped_rows must be >= 0, got {manifest_deduped}")
                cap_total = len(preset_cfg["baywheels_months"]) * max_per_mo
                if expected["capped"] is False and ref_rows >= cap_total:
                    raise RuntimeError(
                        f"Manifest raw_bike_trips has capped=False despite reference_rows={ref_rows} reaching full monthly cap ({cap_total})"
                    )
                extra_months = sorted(set(scan["all_month_rows"].keys()) - set(exp_months))
                if extra_months:
                    raise RuntimeError(f"raw_bike_trips has out-of-window months: {extra_months}")
                over_cap = {m: c for m, c in scan["all_month_rows"].items() if c > max_per_mo}
                if over_cap:
                    raise RuntimeError(f"raw_bike_trips violates monthly cap ({max_per_mo}): {over_cap}")
                _validate_archive_provenance(
                    expected.get("archive_keys"),
                    expected.get("archive_sha256s"),
                    preset_cfg["baywheels_months"],
                    f"manifest({manifest_path.name})",
                )
                if (is_exact_ref or mode == "strict-sha256") and name in local_receipt_tables:
                    rmeta = local_receipt_tables[name]
                    _validate_archive_provenance(
                        rmeta.get("archive_keys"),
                        rmeta.get("archive_sha256s"),
                        preset_cfg["baywheels_months"],
                        f"local-receipt({receipt_path.name})",
                    )
                    if not isinstance(rmeta.get("capped"), bool):
                        raise RuntimeError(
                            f"Local receipt raw_bike_trips.capped must be a strict bool, got {rmeta.get('capped')!r}"
                        )
                    r_deduped = _require_strict_int(rmeta.get("deduped_rows"), "local-receipt.raw_bike_trips.deduped_rows")
                    if r_deduped < 0:
                        raise RuntimeError(f"Local receipt raw_bike_trips.deduped_rows must be >= 0, got {r_deduped}")
                    if is_exact_ref and rmeta["capped"] != expected["capped"]:
                        raise RuntimeError(
                            f"Bay Wheels capped mismatch: manifest={expected['capped']!r} != local_receipt={rmeta['capped']!r}"
                        )
                    if is_exact_ref and r_deduped != manifest_deduped:
                        raise RuntimeError(
                            f"Bay Wheels deduped_rows mismatch: manifest={manifest_deduped} != local_receipt={r_deduped}"
                        )
                    if rmeta.get("archive_keys") != expected["archive_keys"] or rmeta.get("archive_sha256s") != expected["archive_sha256s"]:
                        if mode == "strict-sha256":
                            hash_drift_mismatches.append(
                                f"{name}: archive provenance differs between manifest and {receipt_path.name}"
                            )
                        else:
                            raise RuntimeError(
                                "Bay Wheels archive provenance mismatch between manifest and local _fetch_receipt.json"
                            )

            # Enforce primary_key uniqueness + non-null for EVERY table declaring a single-column primary_key,
            # and enforce parking amount/duplicate-page integrity on keyless `raw_parking_transactions`.
            pk_col = cfg.get("primary_key")
            if is_pack:
                _check_pack_rows(con, name, cfg, p, n_rows, expected_preset)
            elif pk_col:
                dups, nulls = _check_pk_unique(con, p, pk_col)
                if nulls > 0 or dups > 0:
                    raise RuntimeError(
                        f"{name} primary_key '{pk_col}' uniqueness violated: nulls={nulls}, duplicates={dups}"
                    )
            if name == "raw_parking_transactions":
                _check_parking_integrity(con, p, name)
            if name == "raw_building_permits":
                _check_permit_monetary_integrity(con, p, name)
            if name == "raw_weather_daily":
                _check_weather_measurement_completeness(
                    con, p, start_date, end_date, is_custom_window=False, label=name
                )

            if actual_sha == expected["reference_sha256"]:
                sha_matches += 1
            elif mode == "strict-sha256":
                hash_drift_mismatches.append(
                    f"{name}: disk={actual_sha[:16]}.. (rows={n_rows}) != manifest={expected['reference_sha256'][:16]}.. (ref_rows={ref_rows})"
                )

            if cfg["kind"] in SOURCE_FILE_KINDS:
                pin = {**expected, "start_date": start_date, "end_date": end_date}
                if not has_source_file_digests(cfg, pin):
                    raise RuntimeError(f"{name}: missing or invalid source file digests in {manifest_path.name}")
                if mode == "strict-sha256":
                    actual_files = local_receipt_tables.get(name, {}).get("source_files")
                    if actual_files != expected["source_files"]:
                        hash_drift_mismatches.append(f"{name}: source archive digests differ from the manifest")

            if mode in ("local-receipt", "strict-sha256"):
                _check_receipt_entry(
                    name,
                    cfg,
                    local_receipt_tables.get(name),
                    expected_preset,
                    preset_cfg,
                    actual_sha=actual_sha,
                    n_rows=n_rows,
                    receipt_name=receipt_path.name,
                )
                receipt_matches += 1

    if mode == "strict-sha256" and hash_drift_mismatches:
        raise SnapshotHashDriftError(
            f"All structural/schema/date/provenance/floor/monetary/PK/PII checks PASSED for "
            f"{len(target_names)}/{len(tables)} tables (preset={manifest['preset']}), but "
            f"{len(hash_drift_mismatches)} table(s) differ in SHA-256 bytes from {manifest_path.name}: "
            + "; ".join(hash_drift_mismatches)
        )

    extra = f" local_receipt_sha256={receipt_matches}/{len(target_names)}" if mode == "local-receipt" else ""
    print(
        f"[verify_snapshot] PASSED mode={mode} preset={manifest['preset']} "
        f"tables={len(target_names)}/{len(tables)} exact_sha256={sha_matches}/{len(target_names)}{extra} email_pii_hits={total_email_hits}"
    )


def check_dev_in_full(dev_dir: Path, full_dir: Path) -> dict[str, Any]:
    """Assert 100% dev-to-full key containment across all tables (keyed tables by key, keyless tables as multisets)
    and report exact non-key attribute diffs cleanly."""
    src = yaml.safe_load(MANIFEST_YAML.read_text())
    datasets = src["datasets"]
    results: dict[str, Any] = {}
    failures: list[str] = []
    total_attr_diffs = 0

    with duckdb.connect(":memory:") as con:
        for name, cfg in datasets.items():
            dp = dev_dir / f"{name}.parquet"
            fp = full_dir / f"{name}.parquet"
            if not dp.exists() or not fp.exists():
                raise FileNotFoundError(f"Missing Parquet for --check-dev-in-full on {name}: dev={dp.exists()} full={fp.exists()}")
            dp_esc = str(dp).replace("'", "''")
            fp_esc = str(fp).replace("'", "''")
            cols = get_raw_schema_columns(name)
            pk_col = cfg.get("primary_key")
            dev_rows = int(pq.read_metadata(dp).num_rows)
            full_rows = int(pq.read_metadata(fp).num_rows)

            if pk_col:
                same_key = f'{_key_sql(pk_col, "d.")} = {_key_sql(pk_col, "f.")}'
                missing_keys = int(
                    con.execute(
                        f'SELECT count(*) FROM read_parquet(\'{dp_esc}\') d '
                        f"ANTI JOIN read_parquet('{fp_esc}') f ON {same_key}"
                    ).fetchone()[0]
                )
                non_pk_cols = [c for c in cols if c not in (pk_col if isinstance(pk_col, list) else [pk_col])]
                if non_pk_cols:
                    diff_pred = " OR ".join(
                        f'd."{c.replace(chr(34), chr(34)*2)}" IS DISTINCT FROM f."{c.replace(chr(34), chr(34)*2)}"'
                        for c in non_pk_cols
                    )
                    attr_diffs = int(
                        con.execute(
                            f'SELECT count(*) FROM read_parquet(\'{dp_esc}\') d '
                            f"INNER JOIN read_parquet('{fp_esc}') f ON {same_key} "
                            f'WHERE {diff_pred}'
                        ).fetchone()[0]
                    )
                else:
                    attr_diffs = 0
                results[name] = {
                    "primary_key": pk_col,
                    "dev_rows": dev_rows,
                    "full_rows": full_rows,
                    "missing_keys": missing_keys,
                    "attribute_diff_rows": attr_diffs,
                }
                total_attr_diffs += attr_diffs
                if missing_keys > 0:
                    failures.append(f"{name}: {missing_keys:,d}/{dev_rows:,d} dev keys missing from full")
            else:
                col_list = ", ".join(f'"{c.replace(chr(34), chr(34)*2)}"' for c in cols)
                join_cond = " AND ".join(
                    f'd."{c.replace(chr(34), chr(34)*2)}" IS NOT DISTINCT FROM f."{c.replace(chr(34), chr(34)*2)}"'
                    for c in cols
                )
                missing_multiset = int(
                    con.execute(
                        f"""
                        WITH d AS (SELECT {col_list}, count(*) AS cnt FROM read_parquet('{dp_esc}') GROUP BY ALL),
                             f AS (SELECT {col_list}, count(*) AS cnt FROM read_parquet('{fp_esc}') GROUP BY ALL)
                        SELECT coalesce(sum(CASE WHEN coalesce(f.cnt, 0) < d.cnt THEN d.cnt - coalesce(f.cnt, 0) ELSE 0 END), 0)
                        FROM d LEFT JOIN f ON {join_cond}
                        """
                    ).fetchone()[0]
                )
                results[name] = {
                    "primary_key": None,
                    "dev_rows": dev_rows,
                    "full_rows": full_rows,
                    "missing_keys": missing_multiset,
                    "attribute_diff_rows": 0,
                }
                if missing_multiset > 0:
                    failures.append(f"{name}: {missing_multiset:,d}/{dev_rows:,d} dev rows missing from full multiset")

    diff_tables = {k: v["attribute_diff_rows"] for k, v in results.items() if v["attribute_diff_rows"] > 0}
    if failures:
        raise RuntimeError(f"Dev-in-full containment FAILED ({len(failures)} table(s)): {'; '.join(failures)}")
    keyed = sum(1 for v in results.values() if v["primary_key"])
    print(
        f"[verify_snapshot] PASSED --check-dev-in-full: {len(results)}/{len(datasets)} tables 100% contained "
        f"({keyed} keyed + {len(results) - keyed} keyless multiset; upstream attribute_diff_rows={total_attr_diffs} across {diff_tables})"
    )
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Write or verify sf_civic snapshot manifest")
    parser.add_argument(
        "--preset",
        choices=["dev", "medium", "full", "recent", "full_through_2026"],
        default="dev",
    )
    parser.add_argument("--raw-dir", type=Path, default=None)
    parser.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="Snapshot manifest path (defaults to snapshots/manifest.json for dev, snapshots/manifest.<preset>.json otherwise)",
    )
    parser.add_argument(
        "--tables",
        default=None,
        help="Optional comma-separated subset of raw_* tables to verify against the committed manifest (for light suites)",
    )
    parser.add_argument("--write", action="store_true", help="Write/refresh snapshot manifest from local raw Parquets")
    parser.add_argument("--mode", choices=["internet", "local-receipt", "strict-sha256"], default="internet")
    parser.add_argument(
        "--check-dev-in-full",
        action="store_true",
        help="Check every dev key or multiset against full_through_2026 and report non-key changes",
    )
    parser.add_argument("--dev-dir", type=Path, default=ROOT_DIR / "data" / "raw" / "dev")
    parser.add_argument("--full-dir", type=Path, default=ROOT_DIR / "data" / "raw" / "full_through_2026")
    args = parser.parse_args()

    if args.check_dev_in_full:
        check_dev_in_full(args.dev_dir, args.full_dir)
        return 0

    raw_dir = args.raw_dir or (ROOT_DIR / "data" / "raw" / args.preset)
    manifest_path = args.manifest or default_manifest_path(args.preset)
    if args.write:
        doc = build_snapshot_manifest(args.preset, raw_dir)
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(doc, indent=2) + "\n")
        print(f"[verify_snapshot] Wrote {manifest_path} ({len(doc['tables'])} tables, preset={args.preset})")
        return 0

    selected = [t.strip() for t in args.tables.split(",") if t.strip()] if args.tables is not None else None
    try:
        verify_snapshot(manifest_path, raw_dir, args.mode, args.preset, selected_tables=selected)
    except SnapshotHashDriftError as exc:
        print(HASH_DRIFT_REASON_TOKEN, file=sys.stderr)
        print(f"[verify_snapshot] {exc}", file=sys.stderr)
        return EXIT_CODE_HASH_DRIFT_ONLY
    except Exception as exc:
        print(f"[verify_snapshot] ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
