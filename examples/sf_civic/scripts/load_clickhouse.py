#!/usr/bin/env python3
"""Load raw `sf_civic` Parquet datasets into local ClickHouse (`sf_civic_raw.*`).

Supports:
  - Clean reproducible `MergeTree()` table creation & Arrow bulk load (dropping stale
    derived schemas so light-suite switches never test leftover tables).
  - `--as-of YYYY-MM-DD`: strict point-in-time clock-cursor replay masking future closes,
    late-filed reports, late-issued permits, and future SCD2 business closures.
  - `--tick <name>`: surgical caching-test mutations on top of real data
    (`equal_sum_swap`, `empty_partition`).
"""

from __future__ import annotations

import argparse
import os
import re
import time
from pathlib import Path
from typing import Any

import clickhouse_connect
import pyarrow as pa

from arrow_io import (
    default_tick_days,
    build_as_of_arrow,
    build_preset_meta_arrow,
    empty_arrow_table,
    parse_as_of_date,
    shared_raw_dir_lock,
    validate_raw_dir_for_preset,
)
from precinct_geography import build_precinct_assignments
from source_coverage import compute_coverage, resolve_date_window
from suite_registry import resolve_suite

ROOT_DIR = Path(__file__).resolve().parents[1]
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _validate_ident(name: str) -> str:
    if not _IDENT_RE.match(name):
        raise ValueError(f"Invalid ClickHouse identifier: {name!r}")
    return name


def load_table(client: Any, db: str, table_name: str, arrow_tbl: pa.Table) -> int:
    _validate_ident(db)
    _validate_ident(table_name)
    cols_ddl = ", ".join(f"`{_validate_ident(field.name)}` Nullable(String)" for field in arrow_tbl.schema)
    client.command(f"DROP TABLE IF EXISTS `{db}`.`{table_name}`")
    client.command(
        f"CREATE TABLE `{db}`.`{table_name}` ({cols_ddl}) "
        f"ENGINE = MergeTree() ORDER BY tuple()"
    )
    # insert_arrow serializes a whole table into a single HTTP request. Page the
    # multi-million-row sources so a replica can keep up even during a restore.
    page_rows = 65_536
    for offset in range(0, arrow_tbl.num_rows, page_rows):
        client.insert_arrow(f"`{db}`.`{table_name}`", arrow_tbl.slice(offset, page_rows))
    return arrow_tbl.num_rows


def apply_surgical_tick(
    client: Any,
    db: str,
    tick: str,
    swap_day: str | None = None,
    delete_day: str | None = None,
) -> dict[str, Any]:
    """Apply targeted adversarial caching mutations onto loaded ClickHouse raw tables."""
    _validate_ident(db)
    if tick == "equal_sum_swap":
        rows = client.query(
            f"""
            SELECT
                service_request_id,
                analysis_neighborhood,
                requested_datetime,
                closed_date,
                dateDiff(
                    'second',
                    parseDateTime64BestEffortOrNull(requested_datetime, 3, 'UTC'),
                    parseDateTime64BestEffortOrNull(closed_date, 3, 'UTC')
                ) AS dur_sec
            FROM `{db}`.raw_311_cases
            WHERE substring(requested_datetime, 1, 10) = {{swap_day:String}}
              AND substring(closed_date, 1, 10) = {{swap_day:String}}
              AND analysis_neighborhood IN ('Mission', 'Sunset/Parkside')
              AND closed_date IS NOT NULL
              AND closed_date > requested_datetime
            ORDER BY analysis_neighborhood, dur_sec DESC, service_request_id
            """,
            parameters={"swap_day": swap_day},
        ).result_rows
        from datetime import datetime, timedelta
        mission_row = next((r for r in rows if r[1] == "Mission" and r[4] is not None and int(r[4]) >= 3600), None)
        sunset_row = next(
            (
                r for r in reversed(rows)
                if r[1] == "Sunset/Parkside" and r[4] is not None
                and (datetime.fromisoformat(str(r[3]).replace("Z", "")) + timedelta(seconds=1800)).strftime("%Y-%m-%d") == swap_day
            ),
            None,
        )
        if not (mission_row and sunset_row):
            raise RuntimeError(f"equal_sum_swap could not find same-day-closed Mission & Sunset/Parkside pair on {swap_day}")
        mission_id, sunset_id = str(mission_row[0]), str(sunset_row[0])
        m_new_closed = (datetime.fromisoformat(str(mission_row[3]).replace("Z", "")) - timedelta(seconds=1800)).strftime("%Y-%m-%dT%H:%M:%S.000")
        s_new_closed = (datetime.fromisoformat(str(sunset_row[3]).replace("Z", "")) + timedelta(seconds=1800)).strftime("%Y-%m-%dT%H:%M:%S.000")
        client.command(
            f"ALTER TABLE `{db}`.raw_311_cases UPDATE closed_date = {{c:String}} "
            f"WHERE service_request_id = {{id:String}} SETTINGS mutations_sync = 1",
            parameters={"c": m_new_closed, "id": mission_id},
        )
        client.command(
            f"ALTER TABLE `{db}`.raw_311_cases UPDATE closed_date = {{c:String}} "
            f"WHERE service_request_id = {{id:String}} SETTINGS mutations_sync = 1",
            parameters={"c": s_new_closed, "id": sunset_id},
        )
        print(f"  [tick:{tick}] shifted same-day closed_date -1800s on Mission ({mission_id}) and +1800s on Sunset/Parkside ({sunset_id}) on {swap_day}")
        return {"swap_day": swap_day, "mission_id": mission_id, "sunset_id": sunset_id, "delta_seconds": 1800}
    if tick == "empty_partition":
        before = client.query(
            f"SELECT count() FROM `{db}`.raw_parking_transactions WHERE substring(session_start_dt, 1, 10) = {{d:String}}",
            parameters={"d": delete_day},
        ).result_rows[0][0]
        if before == 0:
            raise RuntimeError(f"empty_partition expected >0 raw_parking_transactions on {delete_day} before deletion")
        client.command(
            f"ALTER TABLE `{db}`.raw_parking_transactions DELETE "
            f"WHERE substring(session_start_dt, 1, 10) = {{d:String}} SETTINGS mutations_sync = 1",
            parameters={"d": delete_day},
        )
        print(f"  [tick:{tick}] deleted {before} raw_parking_transactions on {delete_day}")
        return {"deleted_day": delete_day, "deleted_rows": int(before)}
    raise ValueError(f"Unknown tick: {tick}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Load sf_civic Parquet datasets into local ClickHouse")
    parser.add_argument(
        "--preset",
        choices=["dev", "medium", "full", "recent", "full_through_2026"],
        default="dev",
    )
    parser.add_argument("--start-date", default=None, help="Custom window start YYYY-MM-DD")
    parser.add_argument("--end-date", default=None, help="Custom window end YYYY-MM-DD (defaults to today when --start-date is set)")
    parser.add_argument("--suite", default="full", help="Named suite (muni, baywheels, transit, safety, housing, full)")
    parser.add_argument("--sources", nargs="*", default=None, help="Individual raw_* tables or short aliases")
    parser.add_argument("--raw-dir", type=Path, default=None)
    parser.add_argument("--database", default="sf_civic_raw")
    parser.add_argument("--host", default=os.environ.get("SF_CIVIC_CH_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("SF_CIVIC_CH_PORT", "18123")))
    parser.add_argument("--user", default=os.environ.get("SF_CIVIC_CH_USER", "sf_civic"))
    parser.add_argument(
        "--password",
        default=os.environ.get("SF_CIVIC_CH_ADMIN_PASSWORD") or os.environ.get("SF_CIVIC_CH_PASSWORD", "sf_civic_dev"),
    )
    parser.add_argument("--as-of", default=None, help="Clock cursor YYYY-MM-DD for real time-replay")
    parser.add_argument("--tick", default=None, choices=["equal_sum_swap", "empty_partition"])
    parser.add_argument("--swap-day", default=None)
    parser.add_argument("--delete-day", default=None)
    parser.add_argument(
        "--strict-manifest",
        type=Path,
        default=None,
        help="Require every loaded Parquet SHA-256 to match this committed snapshots/manifest*.json inside LOCK_SH",
    )
    parser.add_argument("--keep-derived", action="store_true", help="Do not drop derived dbt schemas before reload")
    args = parser.parse_args()
    swap_day, delete_day = default_tick_days(args.preset)
    args.swap_day = args.swap_day or swap_day
    args.delete_day = args.delete_day or delete_day

    _validate_ident(args.database)
    as_of = parse_as_of_date(args.as_of)
    resolved = resolve_suite(args.suite, args.sources)
    win = resolve_date_window(preset=args.preset, start_date=args.start_date, end_date=args.end_date)
    is_custom_window = win.mode == "custom"
    raw_dir = args.raw_dir or (ROOT_DIR / "data" / "raw" / win.out_dir_name)
    total = 0
    t_all = time.monotonic()
    with shared_raw_dir_lock(raw_dir):
        missing = [t for t in resolved.fetch_tables if not (raw_dir / f"{t}.parquet").exists()]
        if missing:
            hint = f"--sources {','.join(args.sources)}" if args.sources else f"--suite {args.suite}"
            raise SystemExit(
                f"Missing Parquet files in {raw_dir}: {', '.join(missing)}. "
                f"Run scripts/fetch_raw.py --preset {args.preset} {hint} first."
            )
        validate_raw_dir_for_preset(
            raw_dir,
            args.preset,
            resolved.fetch_tables,
            start_date_override=win.start_date if is_custom_window else None,
            end_date_override=win.end_date if is_custom_window else None,
            strict_manifest=args.strict_manifest,
        )

        client = clickhouse_connect.get_client(
            host=args.host, port=args.port, username=args.user, password=args.password
        )
        if not args.keep_derived:
            cluster = os.environ.get("SF_CIVIC_CH_CLUSTER", "sf_civic_local")
            for rep_tbl in (
                "sf_civic_core._ehat_server_canary",
                "sf_civic_marts._ehat_server_marts_probe",
            ):
                try:
                    client.command(f"DROP TABLE IF EXISTS {rep_tbl} ON CLUSTER '{cluster}' SYNC")
                except Exception:
                    client.command(f"DROP TABLE IF EXISTS {rep_tbl} SYNC")
            for derived_db in (
                "sf_civic_stg",
                "sf_civic_core",
                "sf_civic_marts",
                "sf_civic_marts_safety",
                "sf_civic_marts_mobility",
                "sf_civic_marts_housing_econ",
                "sf_civic_marts_exec",
                "sf_civic_exports",
            ):
                client.command(f"DROP DATABASE IF EXISTS `{derived_db}` SYNC")
        for db in (
            args.database,
            "sf_civic",
            "sf_civic_stg",
            "sf_civic_core",
            "sf_civic_marts",
            "sf_civic_marts_safety",
            "sf_civic_marts_mobility",
            "sf_civic_marts_housing_econ",
            "sf_civic_marts_exec",
            "sf_civic_exports",
        ):
            client.command(f"CREATE DATABASE IF NOT EXISTS `{db}`")

        print(
            f"[load_clickhouse] target={args.host}:{args.port} db={args.database} "
            f"suite={resolved.name} preset={args.preset} as_of={as_of or 'ALL'} "
            f"tables={len(resolved.fetch_tables)} stubs={len(resolved.stub_tables)}"
        )

        for tname in resolved.fetch_tables:
            t0 = time.monotonic()
            p = raw_dir / f"{tname}.parquet"
            arrow_tbl = build_as_of_arrow(tname, p, as_of)
            n = load_table(client, args.database, tname, arrow_tbl)
            total += n
            print(f"  LOADED {tname:26s} {n:8,d} rows ({time.monotonic() - t0:4.2f}s)")

        for tname in resolved.stub_tables:
            load_table(client, args.database, tname, empty_arrow_table(tname))
        if resolved.stub_tables:
            print(f"  STUBS  created {len(resolved.stub_tables)} empty 0-row tables for unselected sources")

        load_table(
            client,
            args.database,
            "_sf_civic_preset_meta",
            build_preset_meta_arrow(
                win.out_dir_name if is_custom_window else args.preset,
                resolved.name,
                as_of,
                window_start_override=win.start_date if is_custom_window else None,
                window_end_override=win.end_date if is_custom_window else None,
            ),
        )
        assignments = build_precinct_assignments(raw_dir, resolved.fetch_tables)
        load_table(client, args.database, "_sf_civic_precinct_assignments", assignments)
        print(f"  LOADED {args.database}._sf_civic_precinct_assignments {assignments.num_rows:,d} rows")
        cov_n = load_table(
            client,
            args.database,
            "_sf_civic_source_coverage",
            compute_coverage(
                raw_dir,
                stub_tables=resolved.stub_tables,
                requested_start=win.start_date,
                requested_end=win.end_date,
                preset=win.preset,
            ),
        )
        print(f"  LOADED _sf_civic_source_coverage  {cov_n:8,d} rows")

        if args.tick:
            apply_surgical_tick(client, args.database, args.tick, args.swap_day, args.delete_day)

    print(f"[load_clickhouse] done: {total:,d} rows loaded in {time.monotonic() - t_all:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
