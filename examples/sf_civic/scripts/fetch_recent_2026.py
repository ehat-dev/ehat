#!/usr/bin/env python3
"""Merge incremental live-tail deltas for the nine replay feeds.

For a complete recent warehouse, use fetch_raw.py --preset recent. The replay only
refreshes feeds with explicit update rules and keeps them separate from pinned data.
"""

from __future__ import annotations

import argparse
import concurrent.futures
from datetime import date, datetime, timedelta, timezone
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx
import pyarrow.parquet as pq
import yaml

from arrow_io import build_as_of_arrow
from fetch_raw import (
    DEFAULT_RUNAWAY_ROW_CAP,
    SOCRATA_COLUMNS,
    _sha256_file,
    _subsample_clause,
    extract_geo_coords,
    fetch_baywheels_range,
    get_raw_schema_columns,
    http_get_with_retry,
    noaa_daily_weather_rows,
    rows_to_parquet,
)
from source_coverage import months_between
from verify_snapshot import _effective_date_column

ROOT_DIR = Path(__file__).resolve().parents[1]
MANIFEST_YAML = ROOT_DIR / "sources_manifest.yml"

# Columns filled in after a row first appears, most decisive first. `--since` also fetches rows whose later event falls
# inside the window, and the merge keeps the row whose later events are newer.
LATER_EVENT_COLUMNS: dict[str, tuple[str, ...]] = {
    "raw_311_cases": ("updated_datetime", "closed_date"),
    "raw_sfpd_incidents": ("report_datetime",),
    "raw_building_permits": ("last_permit_activity_date", "status_date", "issued_date", "approved_date"),
    "raw_traffic_crashes": ("data_updated_at",),
    "raw_fire_ems_calls": (
        "available_dttm", "hospital_dttm", "transport_dttm", "on_scene_dttm", "response_dttm", "dispatch_dttm", "entry_dttm",
    ),
    "raw_parking_transactions": ("session_end_dt",),
    "raw_bike_trips": ("ended_at",),
}

# Natural key for tables with primary_key: null. The session end is left out because it is unknown until it passes.
COMPOSITE_KEY_COLS: dict[str, tuple[str, ...]] = {
    "raw_parking_transactions": (
        "transmission_datetime",
        "post_id",
        "street_block",
        "payment_type",
        "meter_event_type",
        "session_start_dt",
        "gross_paid_amt",
    ),
}

LIVE_TAIL_DEFAULT_TABLES: tuple[str, ...] = (
    "raw_weather_daily",
    "raw_traffic_crashes",
    "raw_sfpd_incidents",
    "raw_311_cases",
    "raw_fire_ems_calls",
    "raw_parking_transactions",
    "raw_building_permits",
    "raw_evictions",
    "raw_bike_trips",
)


def _fetch_socrata_pages(
    client: httpx.Client,
    name: str,
    base_url: str,
    where_clause: str | None,
    order_expr: str,
    window_cap: int | None,
) -> tuple[list[dict[str, Any]], bool]:
    raw_cols = SOCRATA_COLUMNS[name]
    page_size = 50_000 if name in ("raw_addresses", "raw_businesses") else 10_000
    select_expr = ",".join(raw_cols)
    rows: list[dict[str, Any]] = []
    offset = 0
    truncated = False

    while window_cap is None or len(rows) < window_cap:
        limit = page_size if window_cap is None else min(page_size, window_cap - len(rows))
        params: dict[str, Any] = {
            "$select": select_expr,
            "$limit": limit,
            "$offset": offset,
            "$order": order_expr,
        }
        if where_clause:
            params["$where"] = where_clause
        resp = http_get_with_retry(client, base_url, params=params, timeout=90.0)
        batch = resp.json()
        if not batch:
            break
        for r in batch:
            extract_geo_coords(r, name)
        rows.extend(batch)
        if len(batch) < limit:
            break
        offset += len(batch)

    if window_cap is not None and len(rows) >= window_cap:
        truncated = True
    return rows, truncated


def _normalize_row_strings(row: dict[str, Any], cols: list[str]) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for c in cols:
        v = row.get(c)
        if v is None:
            out[c] = None
        elif isinstance(v, (dict, list)):
            out[c] = json.dumps(v, separators=(",", ":"))
        else:
            out[c] = str(v)
    return out


def _read_parquet_rows(path: Path, cols: list[str]) -> list[dict[str, str | None]]:
    tbl = pq.read_table(path, columns=cols)
    return tbl.to_pylist()


def _watermark_from_rows(rows: list[dict[str, Any]], date_col: str, later_cols: tuple[str, ...]) -> dict[str, str | None]:
    dates = [str(r[date_col])[:10] for r in rows if r.get(date_col)]
    later = [str(r[c])[:10] for r in rows for c in later_cols if r.get(c)]
    return {
        "min_date": min(dates, default=None),
        "max_date": max(dates, default=None),
        "max_later_event_date": max(later, default=None),
    }


def delta_where(name: str, date_col: str, since_iso: str, until_iso: str, base_start_iso: str) -> str:
    """SoQL filter for rows that start in the window, or started since `base_start_iso` and have a later event in it."""
    def in_window(col: str) -> str:
        return f"({col} >= '{since_iso}T00:00:00.000' AND {col} <= '{until_iso}T23:59:59.999')"

    where = in_window(date_col)
    if later_cols := LATER_EVENT_COLUMNS.get(name):
        later_event = " OR ".join(in_window(c) for c in later_cols)
        first, carry_in = base_start_iso, ""
        if name == "raw_311_cases":
            # Cases opened up to a year earlier count while they were still open at the start of the base window
            first = (date.fromisoformat(base_start_iso) - timedelta(days=365)).isoformat()
            carry_in = (
                f" AND ({date_col} >= '{base_start_iso}T00:00:00.000' OR closed_date IS NULL "
                f"OR closed_date >= '{base_start_iso}T00:00:00.000')"
            )
        where = (
            f"({where} OR (({later_event}) AND {date_col} >= '{first}T00:00:00.000' "
            f"AND {date_col} <= '{until_iso}T23:59:59.999'{carry_in}))"
        )
    if sub := _subsample_clause(name, date_col, "recent"):
        where = f"{where} AND ({sub})"
    return where


def _rows_as_of(name: str, rows: list[dict[str, Any]], cols: list[str], until_iso: str) -> list[dict[str, Any]]:
    """Hide what the publisher did not know yet at the end of `until_iso`, by the rules that also seed a replay."""
    if not rows:
        return []
    with tempfile.TemporaryDirectory(prefix="sf_civic_delta_") as tmp:
        path = Path(tmp) / f"{name}.parquet"
        rows_to_parquet(rows, cols, path)
        return build_as_of_arrow(name, path, until_iso).to_pylist()


def _normalize_ts_key(val: str | None) -> str:
    """Normalize ISO date/timestamp strings to fixed-width precision for freshness comparisons."""
    if not val:
        return ""
    s = val.strip()
    if not s:
        return ""
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return f"{s}T00:00:00.000000"
    if len(s) >= 19 and s[4] == "-" and s[7] == "-" and s[10] in ("T", " "):
        tail = s[19:]
        if "Z" in tail or "+" in tail or "-" in tail:
            try:
                dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
                if dt.tzinfo is not None:
                    dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
                return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")
            except ValueError:
                return s
        base = f"{s[:10]}T{s[11:19]}"
        if not tail:
            return f"{base}.000000"
        if tail.startswith("."):
            frac = tail[1:]
            if frac.isdigit():
                return f"{base}.{frac.ljust(6, '0')[:6]}"
    return s


def _merge_delta_rows(
    table_name: str,
    pk_col: str | None,
    cols: list[str],
    existing_rows: list[dict[str, Any]],
    delta_rows: list[dict[str, Any]],
) -> tuple[list[dict[str, str | None]], int, int]:
    """Upsert delta rows by primary key, or by natural key for a table without one.

    A changed row replaces the stored one unless its later events are older, so publisher corrections arrive and
    re-running an earlier window changes nothing. Returns (merged_rows, inserted_count, updated_count).
    """
    key_cols = (pk_col,) if pk_col else COMPOSITE_KEY_COLS[table_name]
    later_cols = LATER_EVENT_COLUMNS.get(table_name, ())

    def _freshness(r: dict[str, str | None]) -> tuple[str, ...]:
        return tuple(_normalize_ts_key(r.get(c)) for c in later_cols)

    by_key: dict[tuple[str | None, ...], dict[str, str | None]] = {}
    counts = {"inserted": 0, "updated": 0}
    for source, rows in (("existing", existing_rows), ("delta", delta_rows)):
        for r in rows:
            nr = _normalize_row_strings(r, cols)
            key = tuple(nr.get(c) for c in key_cols)
            if pk_col and not (key[0] or "").strip():
                continue
            prev = by_key.get(key)
            if prev is None:
                by_key[key] = nr
                counts["inserted"] += source == "delta"
                continue
            if table_name == "raw_weather_daily":
                # A later NOAA response can lack a measure that an earlier one had
                nr = {c: prev[c] if v is None else v for c, v in nr.items()}
            if nr != prev and _freshness(nr) >= _freshness(prev):
                by_key[key] = nr
                counts["updated"] += source == "delta"

    merged = sorted(by_key.values(), key=lambda r: tuple(r.get(c) or "" for c in key_cols))
    return merged, counts["inserted"], counts["updated"]


def run_incremental_since(
    src_manifest: dict[str, Any],
    since_iso: str,
    until_iso: str,
    base_start_iso: str,
    out_dir: Path,
    *,
    tables_subset: list[str] | None,
    max_bike_rows_per_month: int,
    workers: int,
) -> dict[str, Any]:
    """Pull incremental live-tail deltas for `[since_iso, until_iso]` and upsert into `out_dir`."""
    # Validate ISO dates
    d_since = date.fromisoformat(since_iso)
    d_until = date.fromisoformat(until_iso)
    if d_until < d_since:
        raise ValueError(f"--until ({until_iso}) must be >= --since ({since_iso})")
    date.fromisoformat(base_start_iso)

    datasets = src_manifest["datasets"]
    targets = tables_subset or list(LIVE_TAIL_DEFAULT_TABLES)
    unknown = [t for t in targets if t not in datasets or t not in LIVE_TAIL_DEFAULT_TABLES]
    if unknown:
        raise ValueError(f"Unsupported incremental table(s) in --tables: {unknown}")

    out_dir.mkdir(parents=True, exist_ok=True)
    base_headers = {"User-Agent": "ehat-sf-civic/0.1"}
    soda_token = os.environ.get("SODA_APP_TOKEN")

    print(
        f"[fetch_recent_2026:since] delta window={since_iso}..{until_iso} "
        f"(base_start={base_start_iso}) tables={len(targets)} out={out_dir}"
    )

    def run_delta_one(name: str) -> tuple[str, dict[str, Any]]:
        t0 = time.monotonic()
        cfg = datasets[name]
        kind = cfg["kind"]
        pk_col = cfg.get("primary_key")
        date_col = _effective_date_column(name, cfg)
        if date_col is None:
            raise ValueError(f"Incremental --since only supports time-series tables (got {name})")
        later_cols = LATER_EVENT_COLUMNS.get(name, ())
        cols = get_raw_schema_columns(name)
        out_path = out_dir / f"{name}.parquet"

        existing_rows: list[dict[str, Any]] = []
        if out_path.exists():
            existing_rows = _read_parquet_rows(out_path, cols)
        wm_before = _watermark_from_rows(existing_rows, date_col, later_cols)

        client_headers = dict(base_headers)
        if kind == "socrata" and soda_token:
            client_headers["X-App-Token"] = soda_token

        extra_meta: dict[str, Any] = {}
        with httpx.Client(headers=client_headers, follow_redirects=True) as client:
            if kind == "socrata":
                where = delta_where(name, date_col, since_iso, until_iso, base_start_iso)
                delta_rows, truncated = _fetch_socrata_pages(
                    client, name, cfg["url"], where, f"{date_col} ASC, :id ASC", DEFAULT_RUNAWAY_ROW_CAP
                )
                if truncated:
                    raise RuntimeError(f"Delta fetch for {name} hit runaway row cap ({DEFAULT_RUNAWAY_ROW_CAP})")
            elif kind == "noaa_ncei":
                delta_rows = noaa_daily_weather_rows(client, cfg, since_iso, until_iso)
            elif kind == "baywheels_s3":
                # Trips still under way at the end of the previous window get their end from the same archive
                first_iso = min([since_iso, *(r["started_at"][:10] for r in existing_rows if not r["ended_at"])])
                delta_rows, extra_meta = fetch_baywheels_range(
                    client,
                    cfg,
                    months_between(date.fromisoformat(first_iso), d_until),
                    first_iso,
                    until_iso,
                    max_bike_rows_per_month,
                    allow_missing_unpublished=True,
                    incremental=True,
                )
            else:
                raise ValueError(f"Unsupported dataset kind: {kind}")

        delta_rows = _rows_as_of(name, delta_rows, cols, until_iso)
        merged_rows, inserted, updated = _merge_delta_rows(name, pk_col, cols, existing_rows, delta_rows)
        if merged_rows:
            rows_to_parquet(merged_rows, cols, out_path)
            digest = _sha256_file(out_path)
            byte_size = out_path.stat().st_size
        else:
            digest = ""
            byte_size = 0

        wm_after = _watermark_from_rows(merged_rows, date_col, later_cols)
        sec = time.monotonic() - t0
        info = {
            "existing_rows": len(existing_rows),
            "delta_fetched_rows": len(delta_rows),
            "inserted_rows": inserted,
            "updated_rows": updated,
            "merged_rows": len(merged_rows),
            "watermark_before": wm_before,
            "watermark_after": wm_after,
            "sha256": digest,
            "bytes": byte_size,
            "elapsed_sec": round(sec, 2),
        }
        if extra_meta:
            info["extra"] = extra_meta
        return name, info

    results: dict[str, Any] = {}
    failures: list[tuple[str, str]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(run_delta_one, name): name for name in targets}
        for fut in concurrent.futures.as_completed(futs):
            name = futs[fut]
            try:
                tname, info = fut.result()
                results[tname] = info
                print(
                    f"  DELTA {tname:26s} fetched={info['delta_fetched_rows']:6,d} "
                    f"+ins={info['inserted_rows']:6,d} ~upd={info['updated_rows']:5,d} "
                    f"total={info['merged_rows']:7,d} max_dt={info['watermark_before']['max_date']}->{info['watermark_after']['max_date']} "
                    f"({info['elapsed_sec']:.1f}s)"
                )
            except Exception as exc:
                failures.append((name, str(exc)))
                print(f"  ERR   {name:26s} {exc}", file=sys.stderr)

    receipt = {
        "mode": "incremental_since",
        "since": since_iso,
        "until": until_iso,
        "base_start": base_start_iso,
        "executed_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tables": {k: results[k] for k in sorted(results)},
        "failures": failures,
    }
    receipt_path = out_dir / "_live_tail_delta_receipt.json"
    tmp_r = receipt_path.with_name(f"{receipt_path.name}.tmp.{os.getpid()}")
    tmp_r.write_text(json.dumps(receipt, indent=2) + "\n")
    os.replace(tmp_r, receipt_path)
    if failures:
        raise RuntimeError(f"Incremental --since had {len(failures)} failure(s): {failures}")
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--since",
        required=True,
        help="Incremental live-tail start date YYYY-MM-DD (merges & deduplicates into --out-dir)",
    )
    parser.add_argument(
        "--until",
        default=None,
        help="Optional upper date bound YYYY-MM-DD for --since mode (defaults to yesterday UTC)",
    )
    parser.add_argument(
        "--base-start",
        default="2026-01-01",
        help="Earliest origination date for retroactive updates/late-filings in --since mode (default: 2026-01-01)",
    )
    parser.add_argument("--out-dir", type=Path, default=None, help="Output Parquet directory (default: data/live_tail)")
    parser.add_argument("--tables", nargs="*", default=None, help="Optional subset of raw_* tables for --since mode")
    parser.add_argument("--max-bike-rows-per-month", type=int, default=15_000)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    src_manifest = yaml.safe_load(MANIFEST_YAML.read_text())
    out_dir = args.out_dir or (ROOT_DIR / "data" / "live_tail")

    until_iso = args.until or (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    run_incremental_since(
        src_manifest,
        args.since,
        until_iso,
        args.base_start,
        out_dir,
        tables_subset=args.tables,
        max_bike_rows_per_month=args.max_bike_rows_per_month,
        workers=args.workers,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
