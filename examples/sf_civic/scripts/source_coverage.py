#!/usr/bin/env python3
"""Date-window resolution and per-source partial-coverage reporting for `sf_civic`.

Supports:
  - Fixed deterministic CI presets (`dev`, `medium`, `full`, `recent`, `full_through_2026`)
  - Arbitrary user date windows (`--start-date YYYY-MM-DD [--end-date YYYY-MM-DD]`), where
    omitting `--end-date` defaults to today's date in San Francisco.
  - Per-source coverage of the window for every dataset in `sources_manifest.yml`. A source is partial when days
    are missing, even if the publisher's usual lag explains them; `partial_reason` says which it is.

Can be run standalone against any `data/raw/<dir>` or imported by `fetch_raw.py` / `build.py`.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
from typing import Any, Collection
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import yaml

ROOT_DIR = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT_DIR / "sources_manifest.yml"
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Fixed warehouse time-spine bounds matching `dim_time_spine` / `dim_time_spine_hourly`
SPINE_MIN_DATE = date(2023, 12, 1)
SPINE_MAX_DATE = date(2028, 12, 31)

# Usual publisher lag in calendar days. It explains missing trailing days; it never makes them complete.
DEFAULT_LAG_TOLERANCE_DAYS: dict[str, int] = {
    "raw_weather_daily": 14,  # NOAA daily summaries measured 12 days behind on 2026-12-28; trailing days only
    "raw_311_cases": 3,
    "raw_sfpd_incidents": 5,
    "raw_fire_ems_calls": 5,
    "raw_parking_transactions": 5,
    "raw_building_permits": 7,
    "raw_evictions": 10,
    "raw_traffic_crashes": 7,   # Vision Zero typically lags 30-60d; flagging >7d makes lag explicit
    "raw_bike_trips": 5,        # Bay Wheels publishes monthly ZIPs after month close
}

# Offices close for weekends and holidays, so most sources have days without records. In the 2024-25 and 2026 data
# the longest such run is 5 days (evictions, 21-25 December 2024). A longer run is reported as missing.
# Sources marked `observed_every_day` in the manifest have no quiet days.
MAX_QUIET_DAYS = 5

# Finance fiscal years end on San Francisco dates
LOCAL_TZ = ZoneInfo("America/Los_Angeles")

# Weather measurement columns matching `dbt_project/models/staging/stg_weather_daily.sql`
# and `scripts/verify_snapshot.py`. A raw weather row is usable ONLY if at least one of these
# columns is non-NULL and non-blank.
WEATHER_MEASUREMENT_COLUMNS: tuple[str, ...] = (
    "temp_max_c",
    "temp_min_c",
    "precipitation_mm",
    "wind_speed_max_kmh",
    "cloud_cover_mean_pct",
)

# `cadence` values of pack sources. Annual and snapshot rows are not chosen by the date window.
ROW_COUNT_CADENCES = ("annual", "snapshot")
CADENCES = ("daily", "hourly", "monthly", "sparse", *ROW_COUNT_CADENCES)

# Scan results used to build a report row but not stored in it
_SCAN_ONLY_KEYS = ("observed_months", "observed_dates", "missing_measure_days")


@dataclass(frozen=True)
class ResolvedWindow:
    mode: str                    # "preset" | "custom"
    preset: str | None
    start_date: str              # YYYY-MM-DD
    end_date: str                # YYYY-MM-DD
    end_was_defaulted_today: bool
    baywheels_months: list[str]  # YYYYMM list covering [start_date, end_date]
    out_dir_name: str            # e.g. "dev" or "custom_2026-01-01_2026-12-26"
    is_pinned_ci_preset: bool    # True only for deterministic committed presets

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _parse_iso(val: str, label: str) -> date:
    if not _ISO_DATE_RE.match(val):
        raise ValueError(f"{label} must be YYYY-MM-DD, got {val!r}")
    return date.fromisoformat(val)


def _validate_spine_bounds(start_d: date, end_d: date) -> None:
    if start_d < SPINE_MIN_DATE or end_d > SPINE_MAX_DATE:
        raise ValueError(
            f"Requested date window {start_d.isoformat()}..{end_d.isoformat()} falls outside "
            f"dim_time_spine / dim_time_spine_hourly bounds "
            f"({SPINE_MIN_DATE.isoformat()}..{SPINE_MAX_DATE.isoformat()})"
        )


def months_between(start: date, end: date) -> list[str]:
    """Return sorted YYYYMM month tokens overlapping [start, end] inclusive."""
    out: list[str] = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append(f"{y:04d}{m:02d}")
        if m == 12:
            y += 1
            m = 1
        else:
            m += 1
    return out


# Through 2024 BART published calendar years ending at 23:59. Monthly files start at
# 03:00 on the first and include 00:00–02:59 on the first of the following month.
BART_MONTHLY_START = date(2025, 1, 1)


def bart_file_periods(patterns: dict[str, str], start: date, end: date) -> list[tuple[date, date, list[str]]]:
    periods = [
        (date(y, 1, 1), date(y, 12, 31), [patterns["through_2024"].format(YYYY=y)])
        for y in range(start.year, min(end.year + 1, BART_MONTHLY_START.year))
    ]
    month = max((start.replace(day=1) - timedelta(days=1)).replace(day=1), BART_MONTHLY_START)
    while month <= end:
        following = (month + timedelta(days=32)).replace(day=1)
        names = [patterns[k].format(YYYYMM=f"{month:%Y%m}") for k in ("from_2025", "from_2025_provisional")]
        periods.append((month, following - timedelta(days=1), names))
        month = following
    return periods


def _bart_complete_days(cfg: dict[str, Any], files: dict[str, str], start: date, end: date) -> set[date]:
    service_days = set()
    for a, b, names in bart_file_periods(cfg["fetch"]["file_patterns"], start, end):
        if any(n in files for n in names):
            service_days.update(a + timedelta(days=i) for i in range((b - a).days + 1))
    return {
        day for day in service_days if start <= day <= end
        and (day < BART_MONTHLY_START or (day > BART_MONTHLY_START and day - timedelta(days=1) in service_days))
    }


def resolve_date_window(
    *,
    preset: str = "dev",
    start_date: str | None = None,
    end_date: str | None = None,
    manifest: dict[str, Any] | None = None,
    today: date | None = None,
) -> ResolvedWindow:
    """Resolve either a named preset or an explicit `--start-date [--end-date]` window.

    Rules:
      - If neither `start_date` nor `end_date` is provided -> use `manifest['presets'][preset]`
        (deterministic CI default `dev` = `2026-07-01..2026-09-30`).
      - If `start_date` is provided and `end_date` is omitted -> default `end_date` to today
        so callers can pull up through the current date effortlessly.
      - If only `end_date` is provided -> default `start_date` to `manifest['presets'][preset]['start_date']`.
    """
    m = manifest if manifest is not None else yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))
    presets = m.get("presets") or {}
    today_d = today or datetime.now(LOCAL_TZ).date()

    if start_date is None and end_date is None:
        if preset not in presets:
            raise ValueError(f"Unknown preset {preset!r}. Available: {sorted(presets.keys())}")
        pcfg = presets[preset]
        s_str = str(pcfg["start_date"])
        e_str = str(pcfg["end_date"])
        s_d = _parse_iso(s_str, "preset.start_date")
        e_d = _parse_iso(e_str, "preset.end_date")
        _validate_spine_bounds(s_d, e_d)
        bw = [str(x) for x in (pcfg.get("baywheels_months") or months_between(s_d, e_d))]
        return ResolvedWindow(
            mode="preset",
            preset=preset,
            start_date=s_str,
            end_date=e_str,
            end_was_defaulted_today=False,
            baywheels_months=bw,
            out_dir_name=preset,
            is_pinned_ci_preset=(preset in ("dev", "medium", "full", "recent", "full_through_2026")),
        )

    base_start = str(presets.get(preset, {}).get("start_date", "2026-07-01"))
    s_d = _parse_iso(start_date or base_start, "--start-date")
    end_defaulted = end_date is None
    e_d = today_d if end_defaulted else _parse_iso(end_date, "--end-date")
    if e_d > today_d:
        raise ValueError(f"--end-date ({e_d}) is after today in San Francisco ({today_d})")
    if s_d > e_d:
        raise ValueError(f"--start-date ({s_d.isoformat()}) cannot be after --end-date ({e_d.isoformat()})")
    _validate_spine_bounds(s_d, e_d)

    # For Bay Wheels monthly ZIPs, any month whose calendar month has not closed yet cannot be
    # published on S3 yet; callers can still inspect available keys via S3 listing.
    all_months = months_between(s_d, e_d)
    slug = f"custom_{s_d.isoformat()}_{'current' if end_defaulted else e_d.isoformat()}"
    return ResolvedWindow(
        mode="custom",
        preset=None,
        start_date=s_d.isoformat(),
        end_date=e_d.isoformat(),
        end_was_defaulted_today=end_defaulted,
        baywheels_months=all_months,
        out_dir_name=slug,
        is_pinned_ci_preset=False,
    )


def is_pack_source(cfg: dict[str, Any]) -> bool:
    """True for sources described by the pack fields (`cadence`, `allow_empty`, ...) of `sources_manifest.yml`."""
    return "pack" in cfg or "cadence" in cfg


def empty_allowed(cfg: dict[str, Any], preset: str | None) -> bool:
    if preset is None or preset.startswith("custom_"):
        preset = "custom"
    return preset in (cfg.get("allow_empty") or [])


def window_dates(arr: pa.ChunkedArray | pa.Array, cfg: dict[str, Any]) -> pa.ChunkedArray | pa.Array:
    """Return each value's YYYY-MM-DD, in `fetch.window_timezone` when the source publishes UTC timestamps."""
    tz_name = (cfg.get("fetch") or {}).get("window_timezone")
    if not tz_name:
        return pc.utf8_slice_codeunits(arr, 0, 10)
    tz = ZoneInfo(tz_name)

    def local_date(val: str | None) -> str | None:
        try:
            ts = datetime.fromisoformat(val) if val else None
        except ValueError:
            return val[:10]
        if ts is None:
            return None
        return (ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)).astimezone(tz).date().isoformat()

    return pa.array([local_date(v) for v in arr.to_pylist()], type=pa.string())


def _receipt_day(entry: dict[str, Any], name: str, path: Path) -> date:
    try:
        fetched = datetime.fromisoformat(entry.get("fetched_at_utc"))
    except (TypeError, ValueError):
        fetched = None
    if fetched is None or fetched.tzinfo is None:
        raise RuntimeError(f"{path} has no valid fetched_at_utc for {name}. Fetch that table again with --force.")
    return fetched.astimezone(LOCAL_TZ).date()


def source_dbt_vars(raw_dir: Path, preset: str, selected: list[str] | None = None) -> dict[str, str]:
    """Use the original download dates as the clock, including in offline builds and historical replays."""
    datasets = yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))["datasets"]
    receipt_path = raw_dir / "_fetch_receipt.json"
    tables = json.loads(receipt_path.read_text(encoding="utf-8"))["tables"]
    result = {"sf_civic_base_preset": preset}
    finance_dates: list[date] = []
    for name in selected if selected is not None else datasets:
        cfg = datasets[name]
        if cfg.get("pack") != "finance" and cfg["kind"] != "usgs_fdsn":
            continue
        local_day = _receipt_day(tables[name], name, receipt_path)
        if cfg["kind"] == "usgs_fdsn":
            result["sf_civic_seismic_complete_through"] = (local_day - timedelta(days=1)).isoformat()
        else:
            finance_dates.append(local_day)
    if finance_dates:
        result["sf_civic_finance_data_through"] = min(finance_dates).isoformat()
    return result


def _date_col_for_dataset(name: str, cfg: dict[str, Any]) -> str | None:
    if is_pack_source(cfg):
        return None if cfg.get("cadence") in ROW_COUNT_CADENCES else cfg.get("date_column")
    if cfg.get("category") == "fact":
        return str(cfg["date_column"])
    if name == "raw_weather_daily":
        return "weather_date"
    return None


def _non_blank_mask(arr: pa.ChunkedArray | pa.Array) -> pa.ChunkedArray | pa.Array:
    """Return a non-null boolean mask for elements that are non-NULL and non-blank (and non-NaN if float)."""
    valid = pc.is_valid(arr)
    if pa.types.is_string(arr.type) or pa.types.is_large_string(arr.type):
        trimmed = pc.utf8_trim_whitespace(arr)
        non_empty = pc.greater(pc.utf8_length(trimmed), 0)
        return pc.and_kleene(valid, pc.fill_null(non_empty, False))
    if pa.types.is_floating(arr.type):
        return pc.and_kleene(valid, pc.fill_null(pc.invert(pc.is_nan(arr)), False))
    return valid


def _scan_parquet_date_bounds(
    parquet_path: Path,
    date_col: str | None,
    req_start: str,
    req_end: str,
    *,
    require_any_non_null_cols: tuple[str, ...] = (),
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Streaming single-pass date bounds scan for one raw Parquet file.

    When `require_any_non_null_cols` is non-empty (e.g. `WEATHER_MEASUREMENT_COLUMNS` for
    `raw_weather_daily`), only rows where AT LEAST ONE listed column is non-NULL and non-blank
    count toward observed dates, min/max bounds, coverage, lag, and interior gaps.

    A `cadence: monthly` row covers every requested day of its month.
    """
    cfg = cfg or {}
    is_monthly = cfg.get("cadence") == "monthly"
    pf = pq.ParquetFile(parquet_path)
    total_rows = int(pf.metadata.num_rows)
    if date_col is None or total_rows == 0:
        return {
            "row_count": total_rows,
            "actual_min_date": None,
            "actual_max_date": None,
            "in_window_min_date": None,
            "in_window_max_date": None,
            "in_window_rows": total_rows,
            "pre_window_rows": 0,
            "distinct_in_window_days": 0,
            "observed_days": 0,
            "observed_dates": [],
            "observed_months": [],
            "max_day_gap": 0,
            "missing_measure_days": {},
        }

    schema_names = set(pf.schema_arrow.names)
    present_req_cols = [c for c in require_any_non_null_cols if c in schema_names]
    if require_any_non_null_cols and not present_req_cols:
        return {
            "row_count": total_rows,
            "actual_min_date": None,
            "actual_max_date": None,
            "in_window_min_date": None,
            "in_window_max_date": None,
            "in_window_rows": 0,
            "pre_window_rows": 0,
            "distinct_in_window_days": 0,
            "observed_days": 0,
            "observed_dates": [],
            "observed_months": [],
            "max_day_gap": 0,
            "missing_measure_days": {},
        }

    read_cols = [date_col] + [c for c in present_req_cols if c != date_col]
    blank_measure_days: dict[str, set[str]] = {c: set() for c in present_req_cols}

    all_min: str | None = None
    all_max: str | None = None
    win_min: str | None = None
    win_max: str | None = None
    win_days: set[str] = set()
    win_rows = 0
    pre_rows = 0
    first_day = f"{req_start[:7]}-01" if is_monthly else req_start

    for rg_idx in range(pf.num_row_groups):
        tbl = pf.read_row_group(rg_idx, columns=read_cols)
        arr = tbl[date_col]
        d_arr = window_dates(arr, cfg)
        keep_mask = pc.is_valid(d_arr)
        if present_req_cols:
            any_meas: pa.ChunkedArray | pa.Array | None = None
            for col in present_req_cols:
                m = _non_blank_mask(tbl[col])
                any_meas = m if any_meas is None else pc.or_kleene(any_meas, m)
                blank_measure_days[col].update(pc.filter(d_arr, pc.invert(m)).to_pylist())
            keep_mask = pc.and_kleene(keep_mask, any_meas)
        valid = pc.filter(d_arr, keep_mask)
        if len(valid) == 0:
            continue
        for item in pc.value_counts(valid).to_pylist():
            d_str = item["values"]
            cnt = int(item["counts"])
            if not isinstance(d_str, str) or not _ISO_DATE_RE.match(d_str):
                continue
            if all_min is None or d_str < all_min:
                all_min = d_str
            if all_max is None or d_str > all_max:
                all_max = d_str
            if d_str < first_day:
                pre_rows += cnt
            elif d_str <= req_end:
                win_rows += cnt
                win_days.add(d_str)
                if win_min is None or d_str < win_min:
                    win_min = d_str
                if win_max is None or d_str > win_max:
                    win_max = d_str

    if is_monthly and win_days:
        months = {d[:7] for d in win_days}
        start_d, end_d = date.fromisoformat(req_start), date.fromisoformat(req_end)
        all_days = ((start_d + timedelta(days=i)).isoformat() for i in range((end_d - start_d).days + 1))
        win_days = {d for d in all_days if d[:7] in months}
        win_min, win_max = min(win_days), max(win_days)

    sorted_days = sorted(win_days)
    max_day_gap = 0
    if len(sorted_days) >= 2:
        parsed_days = [date.fromisoformat(d) for d in sorted_days]
        max_day_gap = max((parsed_days[i + 1] - parsed_days[i]).days for i in range(len(parsed_days) - 1))

    return {
        "row_count": total_rows,
        "actual_min_date": all_min,
        "actual_max_date": all_max,
        "in_window_min_date": win_min,
        "in_window_max_date": win_max,
        "in_window_rows": win_rows,
        "pre_window_rows": pre_rows,
        "distinct_in_window_days": len(win_days),
        "observed_days": len(win_days),
        "observed_dates": sorted_days,
        "observed_months": sorted({d[:7] for d in win_days}),
        "max_day_gap": max_day_gap,
        "missing_measure_days": {c: n for c, days in blank_measure_days.items() if (n := len(days & win_days))},
    }


def _runs_without(days: list[date], first: date, last: date) -> list[tuple[date, date]]:
    """Return the (first day, last day) of each unbroken run in `[first, last]` that has none of the sorted `days`."""
    edges = [first - timedelta(days=1), *days, last + timedelta(days=1)]
    return [(a + timedelta(days=1), b - timedelta(days=1)) for a, b in zip(edges, edges[1:]) if (b - a).days > 1]


def build_source_coverage_report(
    raw_dir: Path,
    requested_start: str,
    requested_end: str,
    *,
    preset: str | None = None,
    manifest: dict[str, Any] | None = None,
    today: date | None = None,
    stub_tables: Collection[str] = (),
) -> dict[str, Any]:
    """Audit every manifest dataset in `raw_dir` against `[requested_start, requested_end]`."""
    today = today or datetime.now(LOCAL_TZ).date()
    m = manifest if manifest is not None else yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))
    datasets: dict[str, dict[str, Any]] = m.get("datasets") or {}
    req_s = _parse_iso(requested_start, "requested_start")
    req_e = _parse_iso(requested_end, "requested_end")
    requested_span_days = (req_e - req_s).days + 1

    receipt_tables: dict[str, Any] = {}
    receipt_path = raw_dir / "_fetch_receipt.json"
    if receipt_path.exists():
        try:
            receipt_tables = (json.loads(receipt_path.read_text(encoding="utf-8")) or {}).get("tables") or {}
        except Exception:
            receipt_tables = {}

    sources_out: list[dict[str, Any]] = []
    partial_sources: list[str] = []
    missing_sources: list[str] = []
    missing_runs: dict[str, list[tuple[date, date]]] = {}
    sparse_sources = {name for name, cfg in datasets.items() if cfg.get("cadence") == "sparse"}

    for name, cfg in datasets.items():
        cat = str(cfg.get("category", "dimension"))
        kind = str(cfg.get("kind", "socrata"))
        date_col = _date_col_for_dataset(name, cfg)
        p = raw_dir / f"{name}.parquet"

        if name in stub_tables or not p.exists():
            missing_sources.append(name)
            sources_out.append(
                {
                    "table_name": name,
                    "category": cat,
                    "kind": kind,
                    "date_column": date_col,
                    "present": False,
                    "row_count": 0,
                    "requested_start_date": requested_start,
                    "requested_end_date": requested_end,
                    "actual_min_date": None,
                    "actual_max_date": None,
                    "in_window_min_date": None,
                    "in_window_max_date": None,
                    "in_window_rows": 0,
                    "pre_window_rows": 0,
                    "distinct_in_window_days": 0,
                    "observed_days": 0,
                    "covered_days": 0,
                    "expected_days": requested_span_days,
                    "requested_span_days": requested_span_days,
                    "start_gap_days": None,
                    "end_lag_days": None,
                    "max_day_gap": None,
                    "has_interior_gaps": False,
                    "coverage_pct": 0.0,
                    "is_partial": True,
                    "partial_reason": "stub_excluded_by_suite" if name in stub_tables else "missing_parquet_file",
                }
            )
            continue

        req_cols = WEATHER_MEASUREMENT_COLUMNS if name == "raw_weather_daily" else ()
        scan = _scan_parquet_date_bounds(
            p,
            date_col,
            requested_start,
            requested_end,
            require_any_non_null_cols=req_cols,
            cfg=cfg,
        )
        if column := cfg.get("as_of_column"):
            # The replay loader removes unpublished rows. Retain the first
            # publication date from the original file to verify empty replays.
            values = pq.read_table(p, columns=[column])[column]
            scan["first_publication_date"] = pc.min(window_dates(values, cfg)).as_py()
        empty_ok = scan["row_count"] == 0 and empty_allowed(cfg, preset)
        data_start = date.fromisoformat(cfg["data_start"]) if cfg.get("data_start") else None
        before_launch = data_start is not None and req_e < data_start
        if date_col is None or (name in sparse_sources and kind != "usgs_fdsn") or (empty_ok and before_launch):
            # Static / SCD2 dimension snapshot, or a pack source whose cadence has no gap check
            is_present = scan["row_count"] > 0 or empty_ok
            if empty_ok:
                static_reason = "empty_allowed"
            elif is_pack_source(cfg):
                static_reason = f"{cfg.get('cadence')}_no_window_check"
            else:
                static_reason = "static_dimension_snapshot"
            sources_out.append(
                {
                    "table_name": name,
                    "category": cat,
                    "kind": kind,
                    "date_column": date_col,
                    "present": True,
                    "requested_start_date": requested_start,
                    "requested_end_date": requested_end,
                    **{k: v for k, v in scan.items() if k not in _SCAN_ONLY_KEYS},
                    "expected_days": requested_span_days,
                    "requested_span_days": requested_span_days,
                    "start_gap_days": 0,
                    "end_lag_days": 0,
                    "has_interior_gaps": False,
                    "coverage_pct": 100.0 if is_present else 0.0,
                    "is_partial": not is_present,
                    "partial_reason": static_reason if is_present else "empty_table",
                }
            )
            if not is_present:
                partial_sources.append(name)
                if date_col:
                    missing_runs[name] = [(req_s, req_e)]
            continue

        # Keep the raw date bounds and event counts. Calendar completeness depends on
        # publication, not whether the final day has an event or just rollover hours.
        available = [date.fromisoformat(d) for d in scan["observed_dates"]]
        receipt = receipt_tables.get(name) or {}
        if kind == "usgs_fdsn":
            fetched = _receipt_day(receipt, name, receipt_path)
            available = [req_s + timedelta(days=i) for i in range(min(requested_span_days, (fetched - req_s).days))]
        elif kind == "bart_od":
            complete = _bart_complete_days(cfg, receipt.get("source_files", {}), req_s, req_e)
            available = [d for d in available if d in complete]
        covered_days = len(available)
        first_expected = max(req_s, data_start) if data_start else req_s
        expected_days = max(0, (req_e - first_expected).days + 1)
        cov_pct = round(100.0 * min(covered_days, expected_days) / max(1, expected_days), 1)
        reasons: list[str] = []
        has_interior_gaps = False
        if not covered_days:
            start_gap = end_lag = requested_span_days
            reasons.append("no_complete_days" if kind in ("usgs_fdsn", "bart_od") else "no_rows_in_requested_window")
            missing_runs[name] = [(first_expected, req_e)]
        else:
            wmin_d, wmax_d = available[0], available[-1]
            start_gap = max(0, (wmin_d - first_expected).days)
            end_lag = max(0, (req_e - wmax_d).days)
            every_day = cfg.get("observed_every_day", False) or cfg.get("cadence") == "monthly" or kind == "usgs_fdsn"
            quiet_days = 0 if every_day else MAX_QUIET_DAYS
            missing = [
                (a, b)
                for a, b in _runs_without(available, first_expected, req_e)
                if (b - a).days + 1 > quiet_days
            ]
            missing_runs[name] = missing
            interior = [(a, b) for a, b in missing if wmin_d < a and b < wmax_d]
            has_interior_gaps = bool(interior)
            if any(a < wmin_d for a, _ in missing):
                reasons.append(f"start_gap_{start_gap}d")
            if interior:
                n_missing = sum((b - a).days + 1 for a, b in interior)
                spans = ",".join(a.isoformat() if a == b else f"{a}..{b}" for a, b in interior)
                reasons.append(f"missing_{n_missing}_interior_days({spans})")
            if any(b > wmax_d for _, b in missing):
                reason = f"end_lag_{end_lag}d"
                usual_lag = cfg.get("lag_tolerance_days", DEFAULT_LAG_TOLERANCE_DAYS.get(name))
                if usual_lag is not None:
                    reason += f"_{'within' if (today - wmax_d).days <= usual_lag else 'beyond'}_usual_publisher_lag"
                if name == "raw_bike_trips":
                    archives = {str(k)[:6] for k in (receipt_tables.get(name) or {}).get("archive_keys") or []}
                    pending = [m for m in months_between(req_s, req_e) if archives and m not in archives]
                    reason += f" (pending S3 zip: {','.join(pending)})" if pending else ""
                reasons.append(reason)
        if kind == "bart_od" and req_s <= BART_MONTHLY_START <= req_e:
            reasons.append("no 00:00–02:59 at the 2025 service-day transition")
        is_partial = bool(reasons)
        if is_partial:
            partial_sources.append(name)
        # A late or absent measure does not make its day missing, so it is reported beside the status.
        notes = [f"{col}_blank_on_{n}_observed_day(s)" for col, n in scan["missing_measure_days"].items()]
        partial_reason = "; ".join([*(reasons or ["complete"]), *notes])

        sources_out.append(
            {
                "table_name": name,
                "category": cat,
                "kind": kind,
                "date_column": date_col,
                "present": True,
                "requested_start_date": requested_start,
                "requested_end_date": requested_end,
                **{k: v for k, v in scan.items() if k not in _SCAN_ONLY_KEYS},
                "expected_days": expected_days,
                "covered_days": covered_days,
                "requested_span_days": requested_span_days,
                "start_gap_days": start_gap,
                "end_lag_days": end_lag,
                "has_interior_gaps": has_interior_gaps,
                "coverage_pct": cov_pct,
                "is_partial": is_partial,
                "partial_reason": partial_reason,
            }
        )

    # Longest run of days that no present dated source is missing. Sparse sources and a program that had not started
    # yet have nothing to miss; a source without any rows is missing the whole window.
    common_start: str | None = None
    common_end: str | None = None
    gap_days: set[date] = set()
    for runs in missing_runs.values():
        for a, b in runs:
            gap_days.update(a + timedelta(days=i) for i in range((b - a).days + 1))
    if missing_runs:
        complete_runs = _runs_without(sorted(gap_days), req_s, req_e)
        common = max(complete_runs, key=lambda run: (run[1] - run[0], run[1]), default=None)
        if common:
            common_start, common_end = common[0].isoformat(), common[1].isoformat()
    interior_gap_sources = sorted(s["table_name"] for s in sources_out if s["has_interior_gaps"])

    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "preset": preset,
        "raw_dir": str(raw_dir),
        "requested_window": {
            "start_date": requested_start,
            "end_date": requested_end,
            "span_days": requested_span_days,
        },
        "common_complete_window": {
            "start_date": common_start,
            "end_date": common_end,
            "has_interior_gaps": bool(interior_gap_sources),
            "interior_gap_sources": interior_gap_sources,
            "excluded_gap_days": len(gap_days),
            "note": "Longest run of days on which no present dated source is missing.",
        },
        "summary": {
            "total_datasets": len(sources_out),
            "present_datasets": sum(1 for s in sources_out if s["present"]),
            "missing_datasets": len(missing_sources),
            "dated_datasets": sum(1 for s in sources_out if s["date_column"] is not None),
            "partial_datasets": len(partial_sources),
            "partial_dataset_names": sorted(partial_sources),
            "missing_dataset_names": sorted(missing_sources),
        },
        "sources": sources_out,
    }


def report_to_arrow_table(report: dict[str, Any]) -> pa.Table:
    """Convert a `build_source_coverage_report` dict into a uniform string-typed Arrow table."""
    rows = report["sources"]
    common_win = report.get("common_complete_window") or {}
    common_start = common_win.get("start_date")
    common_end = common_win.get("end_date")
    common_start_str = None if common_start is None else str(common_start)
    common_end_str = None if common_end is None else str(common_end)
    cols = [
        "table_name", "category", "kind", "date_column", "present",
        "row_count", "requested_start_date", "requested_end_date",
        "actual_min_date", "actual_max_date", "in_window_min_date", "in_window_max_date",
        "in_window_rows", "pre_window_rows", "distinct_in_window_days",
        "observed_days", "covered_days", "expected_days",
        "requested_span_days", "start_gap_days", "end_lag_days",
        "max_day_gap", "has_interior_gaps",
        "coverage_pct", "is_partial", "partial_reason", "first_publication_date",
    ]
    arrays = {
        c: pa.array([None if r.get(c) is None else str(r.get(c)) for r in rows], type=pa.string())
        for c in cols
    }
    n_rows = len(rows)
    arrays["common_window_start"] = pa.array([common_start_str] * n_rows, type=pa.string())
    arrays["common_window_end"] = pa.array([common_end_str] * n_rows, type=pa.string())
    return pa.table(arrays)


def compute_coverage(
    raw_dir: Path,
    requested_start: str,
    requested_end: str,
    *,
    preset: str | None = None,
    manifest: dict[str, Any] | None = None,
    stub_tables: Collection[str] = (),
) -> pa.Table:
    """Recompute under the loader's shared lock. Cached coverage can predate the current rules."""
    report = build_source_coverage_report(
        raw_dir,
        requested_start,
        requested_end,
        preset=preset,
        manifest=manifest,
        stub_tables=stub_tables,
    )
    return report_to_arrow_table(report)


def write_source_coverage_parquet(report: dict[str, Any], out_parquet: Path) -> None:
    """Write per-source date-window & partial-lag metadata as a Parquet table loadable into warehouses."""
    tbl = report_to_arrow_table(report)
    out_parquet.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_parquet.with_name(f".{out_parquet.name}.tmp.{os.getpid()}")
    try:
        pq.write_table(tbl, tmp, compression="zstd")
        os.replace(tmp, out_parquet)
    except BaseException:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise


def format_coverage_table(report: dict[str, Any]) -> str:
    """Render a compact human-readable table of per-source date windows and partial flags."""
    req = report["requested_window"]
    com = report["common_complete_window"]
    summ = report["summary"]
    gap_note = ""
    if com.get("has_interior_gaps"):
        gap_note = f" [INTERIOR GAPS in {', '.join(com['interior_gap_sources'])}]"
    lines = [
        f"=== sf_civic Source Date-Window Coverage ({req['start_date']} .. {req['end_date']}, {req['span_days']}d) ===",
        f"Common complete window across all dated sources: {com['start_date']} .. {com['end_date']}{gap_note} | "
        f"Partial: {summ['partial_datasets']} ({', '.join(summ['partial_dataset_names']) or 'none'})",
        f"{'Dataset':26s} {'Kind':11s} {'Rows':>10s} {'Min Date':10s} {'Max Date':10s} {'Days':>9s} {'Lag':>5s} {'Cov%':>6s}  Status",
        "-" * 118,
    ]
    for s in report["sources"]:
        if not s["present"]:
            lines.append(f"{s['table_name']:26s} {s['kind']:11s} {'MISSING':>10s} {'-':10s} {'-':10s} {'0/-':>9s} {'-':>5s} {'0.0%':>6s}  MISSING")
            continue
        if s["date_column"] is None:
            lines.append(
                f"{s['table_name']:26s} {s['kind']:11s} {s['row_count']:10,d} {'(static)':10s} {'(static)':10s} "
                f"{'(static)':>9s} {'0d':>5s} {s['coverage_pct']:5.1f}%  {s['partial_reason']}"
            )
            continue
        flag = f"PARTIAL: {s['partial_reason']}" if s["is_partial"] else s["partial_reason"].replace("complete", "COMPLETE", 1)
        lag_str = f"{s['end_lag_days']}d" if s["end_lag_days"] is not None else "-"
        days_str = f"{s.get('covered_days', s['observed_days'])}/{s['expected_days']}"
        lines.append(
            f"{s['table_name']:26s} {s['kind']:11s} {s['row_count']:10,d} "
            f"{(s['in_window_min_date'] or '-'):10s} {(s['in_window_max_date'] or '-'):10s} "
            f"{days_str:>9s} {lag_str:>5s} {s['coverage_pct']:5.1f}%  {flag}"
        )
    lines.append(f"Days counts covered dates, including completed quiet USGS days and excluding partial BART days. Up to {MAX_QUIET_DAYS} empty days in a row are normal where an office closes.")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Resolve date window and report per-source partial coverage for sf_civic")
    parser.add_argument("--preset", default="dev", help="Named preset (default: dev)")
    parser.add_argument("--start-date", default=None, help="Custom start date YYYY-MM-DD")
    parser.add_argument("--end-date", default=None, help="Custom end date YYYY-MM-DD (defaults to today when --start-date is set)")
    parser.add_argument("--raw-dir", type=Path, default=None, help="Raw Parquet directory to inspect")
    parser.add_argument("--json-out", type=Path, default=None, help="Optional output JSON report path")
    parser.add_argument("--parquet-out", type=Path, default=None, help="Optional output Parquet metadata table path")
    args = parser.parse_args()

    win = resolve_date_window(preset=args.preset, start_date=args.start_date, end_date=args.end_date)
    raw_dir = args.raw_dir or (ROOT_DIR / "data" / "raw" / win.out_dir_name)
    report = build_source_coverage_report(raw_dir, win.start_date, win.end_date, preset=win.preset)
    report["resolved_window"] = win.to_dict()

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        tmp = args.json_out.with_name(f".{args.json_out.name}.tmp.{os.getpid()}")
        tmp.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, args.json_out)

    if args.parquet_out:
        write_source_coverage_parquet(report, args.parquet_out)

    print(format_coverage_table(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
