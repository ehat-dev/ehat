#!/usr/bin/env python3
"""Shared Parquet -> Arrow clock-cursor (`--as-of`) filtering and 0-row stub helpers.

Kept free of `clickhouse_connect` imports so offline DuckDB runs stay cleanly decoupled.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import fcntl
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Iterator
from zoneinfo import ZoneInfo

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from fetch_raw import (
    _manifest_datasets,
    check_bart_archives,
    get_raw_schema_columns,
    has_source_file_digests,
    uses_date_window,
    window_start,
)
import source_coverage

ROOT_DIR = Path(__file__).resolve().parents[1]
MANIFEST_YAML = ROOT_DIR / "sources_manifest.yml"
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


@contextmanager
def shared_raw_dir_lock(raw_dir: Path) -> Iterator[None]:
    """Acquire a shared advisory flock (`LOCK_SH`) on `<raw_dir>/.fetch.lock`, matching
    `fetch_raw.py:publish_staged_batch`'s exclusive `LOCK_EX` so receipt SHA-256 verification
    and Parquet loading always observe a single consistent published generation."""
    if not raw_dir.exists():
        raise RuntimeError(f"Raw directory does not exist: {raw_dir}")
    lock_path = raw_dir / ".fetch.lock"
    try:
        lock_fh = lock_path.open("a+")
    except OSError:
        if not lock_path.exists():
            raise
        lock_fh = lock_path.open("rb")
    with lock_fh:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_SH)
        try:
            yield
        finally:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)


def sha256_file(path: Path) -> str:
    """Compute hex SHA-256 digest of a file in streaming 1 MiB chunks."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def default_tick_days(preset: str) -> tuple[str, str]:
    """Standalone replay examples use dates inside their preset. Time Machine passes its own."""
    if preset in ("medium", "full"):
        return "2025-02-14", "2025-02-10"
    return "2026-08-14", "2026-08-10"


def parse_as_of_date(value: str | None) -> str | None:
    """Validate and normalize an ISO YYYY-MM-DD clock cursor."""
    if value is None:
        return None
    return date.fromisoformat(value).isoformat()


def _day_start(cfg: dict[str, Any], day: date) -> str:
    """Lower bound of local calendar `day` in the text form of the source's date column.

    A source with `fetch.window_timezone` stores UTC timestamps, so its local days start at a UTC hour.
    """
    tz = (cfg.get("fetch") or {}).get("window_timezone")
    if not tz:
        return day.isoformat()
    local_midnight = datetime.combine(day, datetime.min.time(), ZoneInfo(tz))
    return local_midnight.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M")


def _as_of_column(cfg: dict[str, Any]) -> str | None:
    """Column that decides when a row of a manifest-declared source became known, or None for snapshots."""
    cadence = cfg.get("cadence")
    if cadence == "snapshot":
        return cfg.get("as_of_column")
    if cfg.get("date_column"):
        return cfg["date_column"]
    # A daily, hourly or monthly dimension, such as air quality, is keyed by its time column
    pk = cfg.get("primary_key")
    return pk if cadence in ("daily", "hourly", "monthly") and isinstance(pk, str) else None


def empty_arrow_table(table_name: str) -> pa.Table:
    """Create a 0-row string-typed Arrow table matching the raw schema for unselected suite stubs."""
    cols = get_raw_schema_columns(table_name)
    return pa.table({c: pa.array([], type=pa.string()) for c in cols})


def validate_raw_dir_for_preset(
    raw_dir: Path,
    preset: str,
    tables: list[str],
    *,
    start_date_override: str | None = None,
    end_date_override: str | None = None,
    strict_manifest: Path | None = None,
) -> dict[str, Any]:
    """Validate `<raw_dir>/_fetch_receipt.json` and on-disk Parquet schemas/windows against `--preset`
    (or an explicit custom date window) BEFORE any warehouse schema/table is dropped, replaced, or
    stamped into `_sf_civic_preset_meta`.

    When `strict_manifest` is provided, ALSO verifies EVERY loaded table's on-disk Parquet SHA-256
    (and `reference_rows`) against that committed `snapshots/manifest*.json` inside the caller's
    `shared_raw_dir_lock(raw_dir)` critical section, preventing TOCTOU substitution between
    `verify_snapshot.py` and warehouse loading.
    """
    manifest = yaml.safe_load(MANIFEST_YAML.read_text())
    is_custom_window = start_date_override is not None or end_date_override is not None
    if not is_custom_window and preset not in manifest["presets"]:
        raise RuntimeError(f"Unknown preset {preset!r} (expected one of {sorted(manifest['presets'])})")
    preset_cfg = manifest["presets"].get(preset, {})
    datasets = manifest["datasets"]
    start_date = str(start_date_override or preset_cfg["start_date"])
    end_date = str(end_date_override or preset_cfg["end_date"])
    total_window_days = (date.fromisoformat(end_date) - date.fromisoformat(start_date)).days + 1

    strict_tables: dict[str, Any] | None = None
    if strict_manifest is not None:
        if is_custom_window:
            raise RuntimeError(
                f"--strict-manifest ({strict_manifest}) cannot be combined with custom date windows"
            )
        if not strict_manifest.exists():
            raise RuntimeError(f"Strict snapshot manifest not found: {strict_manifest}")
        try:
            strict_doc = json.loads(strict_manifest.read_text(encoding="utf-8"))
        except Exception as exc:
            raise RuntimeError(f"Malformed strict manifest {strict_manifest}: {exc}") from exc
        if not isinstance(strict_doc, dict):
            raise RuntimeError(f"Invalid strict manifest object in {strict_manifest}")
        if strict_doc.get("schema_version") != 3 or isinstance(strict_doc.get("schema_version"), bool):
            raise RuntimeError(
                f"Unsupported strict manifest schema_version={strict_doc.get('schema_version')!r} in {strict_manifest}"
            )
        if strict_doc.get("preset") != preset:
            raise RuntimeError(
                f"Strict manifest preset mismatch: {strict_manifest} has preset={strict_doc.get('preset')!r}, "
                f"expected {preset!r}"
            )
        strict_win = strict_doc.get("window") or {}
        if strict_win.get("start_date") != start_date or strict_win.get("end_date") != end_date:
            raise RuntimeError(
                f"Strict manifest window mismatch in {strict_manifest}: "
                f"{strict_win.get('start_date')}..{strict_win.get('end_date')} != {start_date}..{end_date}"
            )
        strict_tables = strict_doc.get("tables")
        if not isinstance(strict_tables, dict):
            raise RuntimeError(f"Strict manifest {strict_manifest} missing 'tables' object")

    receipt_path = raw_dir / "_fetch_receipt.json"
    if not receipt_path.exists():
        raise RuntimeError(
            f"Refusing to load {raw_dir} under --preset {preset}: missing {receipt_path}. "
            f"Run scripts/fetch_raw.py --preset {preset} first."
        )
    try:
        receipt = json.loads(receipt_path.read_text())
    except Exception as exc:
        raise RuntimeError(f"Malformed {receipt_path}: {exc}") from exc
    if not isinstance(receipt, dict):
        raise RuntimeError(f"Invalid receipt object in {receipt_path}")

    rec_preset = receipt.get("preset")
    if not is_custom_window and rec_preset != preset:
        raise RuntimeError(
            f"Raw directory preset mismatch: {receipt_path} has preset={rec_preset!r}, "
            f"refusing to load under --preset {preset!r}"
        )
    if receipt.get("start_date") != start_date or receipt.get("end_date") != end_date:
        raise RuntimeError(
            f"Raw directory window mismatch: {receipt_path} has "
            f"{receipt.get('start_date')}..{receipt.get('end_date')}, "
            f"expected {start_date}..{end_date} for --preset {preset}"
        )

    rec_tables = receipt.get("tables") or {}
    check_bart_archives(datasets, rec_tables, tables)
    with duckdb.connect(":memory:") as con:
        for tname in tables:
            p = raw_dir / f"{tname}.parquet"
            if not p.exists():
                raise RuntimeError(f"Missing Parquet {p} for --preset {preset}")
            expected_cols = get_raw_schema_columns(tname)
            pf_schema = pq.read_schema(p)
            if pf_schema.names != expected_cols:
                raise RuntimeError(f"Schema mismatch on {p}: got {pf_schema.names}, expected {expected_cols}")
            n_rows = pq.read_metadata(p).num_rows
            cfg = datasets[tname]
            if n_rows <= 0 and not source_coverage.empty_allowed(cfg, "custom" if is_custom_window else preset):
                raise RuntimeError(f"Empty Parquet {p} (0 rows)")

            rmeta = rec_tables.get(tname)
            if not isinstance(rmeta, dict):
                raise RuntimeError(f"Receipt {receipt_path} missing table entry for {tname}")
            if not has_source_file_digests(cfg, rmeta):
                raise RuntimeError(f"Missing or invalid source file digests for {tname} in {receipt_path}")
            if rmeta.get("preset") != preset:
                raise RuntimeError(
                    f"Receipt table {tname} preset mismatch: {rmeta.get('preset')!r} != {preset!r}"
                )
            if rmeta.get("start_date") != start_date or rmeta.get("end_date") != end_date:
                raise RuntimeError(
                    f"Receipt table {tname} window mismatch: "
                    f"{rmeta.get('start_date')}..{rmeta.get('end_date')} != {start_date}..{end_date}"
                )
            if rmeta.get("truncated"):
                raise RuntimeError(f"Receipt marks {tname} as truncated; refusing to load")
            rec_rows = rmeta.get("rows")
            if isinstance(rec_rows, bool) or not isinstance(rec_rows, int) or rec_rows != n_rows:
                raise RuntimeError(
                    f"Row-count mismatch on {p}: disk={n_rows} != receipt={rec_rows!r}"
                )
            rec_sha = rmeta.get("sha256")
            if not isinstance(rec_sha, str) or not _SHA256_HEX_RE.match(rec_sha):
                raise RuntimeError(
                    f"Receipt {receipt_path} missing or malformed 64-hex sha256 for {tname}: {rec_sha!r}"
                )
            actual_sha = sha256_file(p)
            if actual_sha != rec_sha:
                raise RuntimeError(
                    f"SHA-256 mismatch on {p}: disk={actual_sha[:16]}.. != receipt={rec_sha[:16]}.. "
                    f"(Parquet file was substituted or altered since fetch)"
                )
            if strict_tables is not None:
                smeta = strict_tables.get(tname)
                if not isinstance(smeta, dict):
                    raise RuntimeError(
                        f"Strict manifest {strict_manifest} missing table entry for {tname}"
                    )
                if smeta.get("source_files") != rmeta.get("source_files"):
                    raise RuntimeError(f"Strict manifest source file digest mismatch on {tname}")
                exp_sha = smeta.get("reference_sha256")
                if not isinstance(exp_sha, str) or not _SHA256_HEX_RE.match(exp_sha):
                    raise RuntimeError(
                        f"Strict manifest {strict_manifest} missing/malformed 64-hex reference_sha256 "
                        f"for {tname}: {exp_sha!r}"
                    )
                if actual_sha != exp_sha:
                    raise RuntimeError(
                        f"Strict manifest SHA-256 mismatch on {p}: disk={actual_sha[:16]}.. != "
                        f"manifest({strict_manifest.name})={exp_sha[:16]}.. "
                        f"(Parquet does not match pinned committed snapshot)"
                    )
                ref_rows = smeta.get("reference_rows")
                if isinstance(ref_rows, bool) or not isinstance(ref_rows, int) or ref_rows != n_rows:
                    raise RuntimeError(
                        f"Strict manifest row-count mismatch on {p}: disk={n_rows} != "
                        f"manifest({strict_manifest.name})={ref_rows!r}"
                    )

            p_esc = str(p).replace("'", "''")
            if tname == "raw_weather_daily":
                if not is_custom_window and n_rows != total_window_days:
                    raise RuntimeError(
                        f"raw_weather_daily in {raw_dir} has {n_rows} rows, expected exact {total_window_days} "
                        f"days for --preset {preset} ({start_date}..{end_date})"
                    )
                mn, mx = con.execute(
                    f"SELECT min(weather_date), max(weather_date) FROM read_parquet('{p_esc}')"
                ).fetchone()
                if not is_custom_window and (mn != start_date or mx != end_date):
                    raise RuntimeError(
                        f"raw_weather_daily date span {mn}..{mx} != expected {start_date}..{end_date} for --preset {preset}"
                    )
            elif "columns" in cfg:
                if n_rows and uses_date_window(cfg):
                    dcol = cfg["date_column"]
                    lower = _day_start(cfg, date.fromisoformat(window_start(cfg, start_date)))
                    upper = _day_start(cfg, date.fromisoformat(end_date) + timedelta(days=1))
                    outside, mn, mx = con.execute(
                        f'''SELECT count(*) FILTER (WHERE ("{dcol}" >= '{lower}' AND "{dcol}" < '{upper}') IS NOT TRUE),
                        min("{dcol}"), max("{dcol}") FROM read_parquet('{p_esc}')'''
                    ).fetchone()
                    if outside:
                        raise RuntimeError(
                            f"{tname} has {outside:,d} rows outside [{lower}, {upper}) for --preset {preset} (span {mn}..{mx})"
                        )
            elif cfg.get("category") == "fact":
                dcol = cfg["date_column"].replace('"', '""')
                allowed_start = (
                    (date.fromisoformat(start_date) - timedelta(days=365)).isoformat()
                    if tname == "raw_311_cases"
                    else start_date
                )
                mn, mx = con.execute(
                    f'SELECT min(substr("{dcol}", 1, 10)), max(substr("{dcol}", 1, 10)) FROM read_parquet(\'{p_esc}\')'
                ).fetchone()
                if not mn or not mx or str(mn) < allowed_start or str(mx) > end_date:
                    raise RuntimeError(
                        f"{tname} date span {mn}..{mx} outside [{allowed_start}, {end_date}] for --preset {preset}"
                    )
                if tname == "raw_bike_trips" and not is_custom_window:
                    max_cap = len(preset_cfg["baywheels_months"]) * int(preset_cfg["max_bike_rows_per_month"])
                    if n_rows > max_cap:
                        raise RuntimeError(
                            f"raw_bike_trips has {n_rows:,d} rows exceeding --preset {preset} cap ({max_cap:,d})"
                        )
    return receipt


def build_preset_meta_arrow(
    preset: str,
    suite: str,
    as_of: str | None,
    *,
    window_start_override: str | None = None,
    window_end_override: str | None = None,
) -> pa.Table:
    """Create the 1-row `sf_civic_raw._sf_civic_preset_meta` table stamping the loaded preset."""
    manifest = yaml.safe_load(MANIFEST_YAML.read_text())
    preset_cfg = manifest["presets"].get(preset, {})
    w_start = str(window_start_override or preset_cfg["start_date"])
    w_end = str(window_end_override or preset_cfg["end_date"])
    loaded_at_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return pa.table({
        "preset": pa.array([preset], type=pa.string()),
        "suite": pa.array([suite], type=pa.string()),
        "window_start": pa.array([w_start], type=pa.string()),
        "window_end": pa.array([w_end], type=pa.string()),
        "as_of_date": pa.array([parse_as_of_date(as_of)], type=pa.string()),
        "loaded_at_utc": pa.array([loaded_at_utc], type=pa.string()),
    })


def build_as_of_arrow(table_name: str, parquet_path: Path, as_of: str | None) -> pa.Table:
    """Read Parquet and optionally apply strict point-in-time (`--as-of`) masking via DuckDB."""
    d = parse_as_of_date(as_of)
    if not d:
        return pq.read_table(parquet_path)

    p = str(parquet_path).replace("'", "''")

    if table_name == "raw_311_cases":
        sql = f"""
        SELECT
            service_request_id,
            requested_datetime,
            CASE WHEN closed_date IS NOT NULL AND substr(closed_date, 1, 10) <= '{d}' THEN closed_date ELSE NULL END AS closed_date,
            CASE
                WHEN updated_datetime IS NOT NULL AND substr(updated_datetime, 1, 10) <= '{d}' THEN updated_datetime
                WHEN closed_date IS NOT NULL AND substr(closed_date, 1, 10) <= '{d}' THEN closed_date
                ELSE requested_datetime
            END AS updated_datetime,
            CASE
                WHEN closed_date IS NOT NULL AND substr(closed_date, 1, 10) > '{d}' THEN 'Open'
                ELSE status_description
            END AS status_description,
            agency_responsible, service_name, service_subtype, service_details,
            address, street, analysis_neighborhood, police_district, supervisor_district,
            source, lat, long
        FROM read_parquet('{p}')
        WHERE substr(requested_datetime, 1, 10) <= '{d}'
        """
    elif table_name == "raw_sfpd_incidents":
        # Late-filed reports become visible only once report_datetime <= as_of
        sql = f"""
        SELECT * FROM read_parquet('{p}')
        WHERE substr(coalesce(report_datetime, incident_datetime), 1, 10) <= '{d}'
        """
    elif table_name == "raw_traffic_crashes":
        # Clamp post-as_of data_updated_at so entity-mart updated_at_column watermarks stay point-in-time pure
        sql = f"""
        SELECT
            unique_id, case_id_pkey, cnn_intrsctn_fkey, collision_datetime, collision_date,
            collision_time, collision_severity, number_injured, number_killed,
            type_of_collision, dph_col_grp, dph_col_grp_description,
            party1_type, party2_type, party_at_fault, ped_action,
            lighting, weather_1, road_surface, control_device,
            primary_rd, secondary_rd, intersection,
            analysis_neighborhood, police_district, supervisor_district,
            tb_latitude, tb_longitude,
            CASE
                WHEN data_updated_at IS NOT NULL AND substr(data_updated_at, 1, 10) <= '{d}'
                THEN data_updated_at
                ELSE collision_datetime
            END AS data_updated_at
        FROM read_parquet('{p}')
        WHERE substr(collision_datetime, 1, 10) <= '{d}'
        """
    elif table_name == "raw_fire_ems_calls":
        sql = f"""
        SELECT
            rowid, call_number, incident_number, unit_id, unit_type,
            call_type, call_type_group, priority, final_priority,
            call_date, received_dttm,
            CASE WHEN entry_dttm IS NOT NULL AND substr(entry_dttm, 1, 10) <= '{d}' THEN entry_dttm ELSE NULL END AS entry_dttm,
            CASE WHEN dispatch_dttm IS NOT NULL AND substr(dispatch_dttm, 1, 10) <= '{d}' THEN dispatch_dttm ELSE NULL END AS dispatch_dttm,
            CASE WHEN response_dttm IS NOT NULL AND substr(response_dttm, 1, 10) <= '{d}' THEN response_dttm ELSE NULL END AS response_dttm,
            CASE WHEN on_scene_dttm IS NOT NULL AND substr(on_scene_dttm, 1, 10) <= '{d}' THEN on_scene_dttm ELSE NULL END AS on_scene_dttm,
            CASE WHEN transport_dttm IS NOT NULL AND substr(transport_dttm, 1, 10) <= '{d}' THEN transport_dttm ELSE NULL END AS transport_dttm,
            CASE WHEN hospital_dttm IS NOT NULL AND substr(hospital_dttm, 1, 10) <= '{d}' THEN hospital_dttm ELSE NULL END AS hospital_dttm,
            CASE WHEN available_dttm IS NOT NULL AND substr(available_dttm, 1, 10) <= '{d}' THEN available_dttm ELSE NULL END AS available_dttm,
            address, battalion, station_area, neighborhoods_analysis_boundaries,
            supervisor_district, zipcode_of_incident, als_unit, number_of_alarms,
            latitude, longitude
        FROM read_parquet('{p}')
        WHERE substr(received_dttm, 1, 10) <= '{d}'
        """
    elif table_name == "raw_parking_transactions":
        # Mask post-as_of session_end_dt (mirrors raw_bike_trips.ended_at masking)
        sql = f"""
        SELECT
            transmission_datetime, post_id, street_block, payment_type,
            meter_event_type, session_start_dt,
            CASE
                WHEN session_end_dt IS NOT NULL AND substr(session_end_dt, 1, 10) <= '{d}'
                THEN session_end_dt
                ELSE NULL
            END AS session_end_dt,
            gross_paid_amt
        FROM read_parquet('{p}')
        WHERE substr(session_start_dt, 1, 10) <= '{d}'
        """
    elif table_name == "raw_building_permits":
        # Mask post-as_of status, status_date, approved_date, issued_date, last_permit_activity_date & revised_cost
        sql = f"""
        SELECT
            record_id, permit_number, permit_type, permit_type_definition,
            CASE
                WHEN status_date IS NOT NULL AND substr(status_date, 1, 10) > '{d}'
                THEN CASE WHEN issued_date IS NOT NULL AND substr(issued_date, 1, 10) <= '{d}' THEN 'issued' ELSE 'filed' END
                WHEN issued_date IS NOT NULL AND substr(issued_date, 1, 10) > '{d}' THEN 'filed'
                ELSE status
            END AS status,
            CASE
                WHEN status_date IS NOT NULL AND substr(status_date, 1, 10) <= '{d}' THEN status_date
                WHEN issued_date IS NOT NULL AND substr(issued_date, 1, 10) <= '{d}' THEN issued_date
                ELSE filed_date
            END AS status_date,
            filed_date,
            CASE WHEN approved_date IS NOT NULL AND substr(approved_date, 1, 10) <= '{d}' THEN approved_date ELSE NULL END AS approved_date,
            CASE WHEN issued_date IS NOT NULL AND substr(issued_date, 1, 10) <= '{d}' THEN issued_date ELSE NULL END AS issued_date,
            CASE
                WHEN last_permit_activity_date IS NOT NULL AND substr(last_permit_activity_date, 1, 10) <= '{d}' THEN last_permit_activity_date
                WHEN issued_date IS NOT NULL AND substr(issued_date, 1, 10) <= '{d}' THEN issued_date
                WHEN approved_date IS NOT NULL AND substr(approved_date, 1, 10) <= '{d}' THEN approved_date
                ELSE filed_date
            END AS last_permit_activity_date,
            estimated_cost,
            CASE WHEN issued_date IS NOT NULL AND substr(issued_date, 1, 10) <= '{d}' THEN revised_cost ELSE NULL END AS revised_cost,
            existing_use, proposed_use, existing_units, proposed_units, adu,
            street_number, street_name, street_suffix, block, lot,
            neighborhoods_analysis_boundaries, supervisor_district, zipcode,
            latitude, longitude
        FROM read_parquet('{p}')
        WHERE substr(filed_date, 1, 10) <= '{d}'
        """
    elif table_name == "raw_evictions":
        sql = f"""
        SELECT * FROM read_parquet('{p}')
        WHERE substr(file_date, 1, 10) <= '{d}'
        """
    elif table_name == "raw_bike_trips":
        # Mask ended_at AND all destination fields whenever the trip had not yet finished by as_of
        sql = f"""
        SELECT
            ride_id, rideable_type, started_at,
            CASE WHEN ended_at IS NOT NULL AND substr(ended_at, 1, 10) <= '{d}' THEN ended_at ELSE NULL END AS ended_at,
            start_station_name, start_station_id,
            CASE WHEN ended_at IS NOT NULL AND substr(ended_at, 1, 10) <= '{d}' THEN end_station_name ELSE NULL END AS end_station_name,
            CASE WHEN ended_at IS NOT NULL AND substr(ended_at, 1, 10) <= '{d}' THEN end_station_id ELSE NULL END AS end_station_id,
            start_lat, start_lng,
            CASE WHEN ended_at IS NOT NULL AND substr(ended_at, 1, 10) <= '{d}' THEN end_lat ELSE NULL END AS end_lat,
            CASE WHEN ended_at IS NOT NULL AND substr(ended_at, 1, 10) <= '{d}' THEN end_lng ELSE NULL END AS end_lng,
            member_casual
        FROM read_parquet('{p}')
        WHERE substr(started_at, 1, 10) <= '{d}'
        """
    elif table_name == "raw_businesses":
        # Real SCD2 time-travel: require later non-null start date <= as_of (matches dim_businesses_scd2.sql)
        # and mask post-as_of closures AND administrative closures!
        sql = f"""
        SELECT
            uniqueid, certificate_number, ttxid,
            full_business_address, city, state, business_zip,
            neighborhoods_analysis_boundaries, supervisor_district,
            CASE WHEN dba_start_date IS NOT NULL AND substr(dba_start_date, 1, 10) <= '{d}' THEN dba_start_date ELSE NULL END AS dba_start_date,
            CASE WHEN dba_end_date IS NOT NULL AND substr(dba_end_date, 1, 10) <= '{d}' THEN dba_end_date ELSE NULL END AS dba_end_date,
            location_start_date,
            CASE WHEN location_end_date IS NOT NULL AND substr(location_end_date, 1, 10) <= '{d}' THEN location_end_date ELSE NULL END AS location_end_date,
            self_reported_naics_code, parking_tax, transient_occupancy_tax,
            CASE
                WHEN (
                    CASE
                        WHEN location_end_date IS NOT NULL AND dba_end_date IS NOT NULL
                        THEN least(substr(location_end_date, 1, 10), substr(dba_end_date, 1, 10))
                        ELSE substr(coalesce(location_end_date, dba_end_date), 1, 10)
                    END
                ) IS NULL OR (
                    CASE
                        WHEN location_end_date IS NOT NULL AND dba_end_date IS NOT NULL
                        THEN least(substr(location_end_date, 1, 10), substr(dba_end_date, 1, 10))
                        ELSE substr(coalesce(location_end_date, dba_end_date), 1, 10)
                    END
                ) > '{d}'
                THEN NULL
                ELSE administratively_closed
            END AS administratively_closed,
            latitude, longitude
        FROM read_parquet('{p}')
        WHERE (
            CASE
                WHEN location_start_date IS NOT NULL AND dba_start_date IS NOT NULL
                THEN greatest(substr(location_start_date, 1, 10), substr(dba_start_date, 1, 10))
                ELSE substr(coalesce(location_start_date, dba_start_date), 1, 10)
            END
        ) IS NULL OR (
            CASE
                WHEN location_start_date IS NOT NULL AND dba_start_date IS NOT NULL
                THEN greatest(substr(location_start_date, 1, 10), substr(dba_start_date, 1, 10))
                ELSE substr(coalesce(location_start_date, dba_start_date), 1, 10)
            END
        ) <= '{d}'
        """
    elif table_name in ("raw_city_spending_revenue", "raw_employee_compensation_agg"):
        # Whole-year observations have no daily posting history. The fiscal year is named for its June end.
        sql = f"SELECT * FROM read_parquet('{p}') WHERE fiscal_year || '-06-30' <= '{d}'"
    elif table_name == "raw_weather_daily":
        sql = f"SELECT * FROM read_parquet('{p}') WHERE weather_date <= '{d}'"
    else:
        cfg = _manifest_datasets().get(table_name) or {}
        as_of_col = _as_of_column(cfg) if "columns" in cfg else None
        if as_of_col is None:
            return pq.read_table(parquet_path)
        end = _day_start(cfg, date.fromisoformat(d) + timedelta(days=1))
        sql = f"""SELECT * FROM read_parquet('{p}') WHERE "{as_of_col}" < '{end}'"""

    with duckdb.connect(":memory:") as con:
        return con.sql(sql).to_arrow_table()
