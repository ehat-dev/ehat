#!/usr/bin/env python3
"""Load raw `sf_civic` Parquet datasets into local DuckDB (`sf_civic_raw.*`) for fast offline CI."""

from __future__ import annotations

import argparse
import os
import time
from pathlib import Path

import duckdb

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


def default_duckdb_path(preset: str) -> Path:
    return ROOT_DIR / "data" / ("sf_civic.duckdb" if preset == "dev" else f"sf_civic_{preset}.duckdb")


def _verify_existing_sf_civic_db(db_path: Path) -> None:
    """Refuse to overwrite an existing DuckDB file unless it already belongs to sf_civic."""
    with duckdb.connect(str(db_path), read_only=True) as con:
        schemas = {r[0] for r in con.execute("SELECT schema_name FROM information_schema.schemata").fetchall()}
    if "sf_civic_raw" not in schemas:
        raise SystemExit(
            f"Refusing to overwrite existing non-sf_civic DuckDB file {db_path} "
            f"(schemas={sorted(schemas)}). Pass --force to replace it explicitly."
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Load sf_civic Parquet datasets into local DuckDB")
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
    parser.add_argument("--db-path", type=Path, default=None, help="DuckDB output path (defaults by --preset)")
    parser.add_argument("--keep-derived", action="store_true", help="Replace raw inputs in one transaction, preserving existing dbt models")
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
    parser.add_argument("--force", action="store_true", help="Allow replacing a non-sf_civic DuckDB file")
    args = parser.parse_args()
    swap_day, delete_day = default_tick_days(args.preset)
    args.swap_day = args.swap_day or swap_day
    args.delete_day = args.delete_day or delete_day

    as_of = parse_as_of_date(args.as_of)
    resolved = resolve_suite(args.suite, args.sources)
    win = resolve_date_window(preset=args.preset, start_date=args.start_date, end_date=args.end_date)
    is_custom_window = win.mode == "custom"
    raw_dir = args.raw_dir or (ROOT_DIR / "data" / "raw" / win.out_dir_name)
    db_path = args.db_path or default_duckdb_path(win.out_dir_name if is_custom_window else args.preset)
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

        db_path.parent.mkdir(parents=True, exist_ok=True)
        if args.keep_derived and not db_path.is_file():
            raise SystemExit(f"--keep-derived requires an existing warehouse: {db_path}")
        if db_path.exists() and (args.keep_derived or not args.force):
            _verify_existing_sf_civic_db(db_path)

        # Build into a sibling temp DB and atomically replace db_path only after all tables load cleanly
        tmp_path = db_path.with_name(f"{db_path.name}.tmp.{os.getpid()}")
        tmp_wal = tmp_path.with_name(tmp_path.name + ".wal")
        for stale in (tmp_path, tmp_wal):
            if stale.exists():
                stale.unlink()

        try:
            with duckdb.connect(str(db_path if args.keep_derived else tmp_path)) as con:
                if args.keep_derived:
                    con.execute("BEGIN TRANSACTION")
                catalog = con.execute("SELECT current_database()").fetchone()[0]
                for schema in (
                    "sf_civic_raw",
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
                    con.execute(f'CREATE SCHEMA IF NOT EXISTS "{catalog}".{schema}')

                for tname in resolved.fetch_tables:
                    p = raw_dir / f"{tname}.parquet"
                    arrow_tbl = build_as_of_arrow(tname, p, as_of)
                    con.register("_tmp_arrow", arrow_tbl)
                    con.execute(f'CREATE OR REPLACE TABLE "{catalog}".sf_civic_raw.{tname} AS SELECT * FROM _tmp_arrow')
                    con.unregister("_tmp_arrow")
                    total += arrow_tbl.num_rows
                    print(f"  LOADED sf_civic_raw.{tname:26s} {arrow_tbl.num_rows:8,d} rows")

                for tname in resolved.stub_tables:
                    arrow_tbl = empty_arrow_table(tname)
                    con.register("_tmp_arrow", arrow_tbl)
                    con.execute(f'CREATE OR REPLACE TABLE "{catalog}".sf_civic_raw.{tname} AS SELECT * FROM _tmp_arrow')
                    con.unregister("_tmp_arrow")
                if resolved.stub_tables:
                    print(f"  STUBS  created {len(resolved.stub_tables)} empty 0-row tables for unselected sources")
                meta_tbl = build_preset_meta_arrow(
                    win.out_dir_name if is_custom_window else args.preset,
                    resolved.name,
                    as_of,
                    window_start_override=win.start_date if is_custom_window else None,
                    window_end_override=win.end_date if is_custom_window else None,
                )
                con.register("_tmp_arrow", meta_tbl)
                con.execute(f'CREATE OR REPLACE TABLE "{catalog}".sf_civic_raw._sf_civic_preset_meta AS SELECT * FROM _tmp_arrow')
                con.unregister("_tmp_arrow")
                assignments = build_precinct_assignments(raw_dir, resolved.fetch_tables)
                con.register("_tmp_arrow", assignments)
                con.execute(f'CREATE OR REPLACE TABLE "{catalog}".sf_civic_raw._sf_civic_precinct_assignments AS SELECT * FROM _tmp_arrow')
                con.unregister("_tmp_arrow")
                print(f"  LOADED sf_civic_raw._sf_civic_precinct_assignments {assignments.num_rows:,d} rows")
                cov_tbl = compute_coverage(
                    raw_dir,
                    stub_tables=resolved.stub_tables,
                    requested_start=win.start_date,
                    requested_end=win.end_date,
                    preset=win.preset,
                )
                con.register("_tmp_arrow", cov_tbl)
                con.execute(f'CREATE OR REPLACE TABLE "{catalog}".sf_civic_raw._sf_civic_source_coverage AS SELECT * FROM _tmp_arrow')
                con.unregister("_tmp_arrow")
                print(f"  LOADED sf_civic_raw._sf_civic_source_coverage {cov_tbl.num_rows:6,d} rows")
                if args.tick == "equal_sum_swap":
                    from datetime import datetime, timedelta
                    swap_day = args.swap_day
                    rows = con.execute(
                        f"""
                        SELECT service_request_id, analysis_neighborhood, requested_datetime, closed_date,
                               date_diff('second', try_cast(requested_datetime as timestamp), try_cast(closed_date as timestamp)) AS dur_sec
                        FROM "{catalog}".sf_civic_raw.raw_311_cases
                        WHERE substring(requested_datetime, 1, 10) = ?
                          AND substring(closed_date, 1, 10) = ?
                          AND analysis_neighborhood IN ('Mission', 'Sunset/Parkside')
                          AND closed_date IS NOT NULL
                          AND closed_date > requested_datetime
                        ORDER BY analysis_neighborhood, dur_sec DESC, service_request_id
                        """,
                        [swap_day, swap_day],
                    ).fetchall()
                    m_row = next((r for r in rows if r[1] == "Mission" and r[4] is not None and int(r[4]) >= 3600), None)
                    s_row = next(
                        (
                            r for r in reversed(rows)
                            if r[1] == "Sunset/Parkside" and r[4] is not None
                            and (datetime.fromisoformat(str(r[3]).replace("Z", "")) + timedelta(seconds=1800)).strftime("%Y-%m-%d") == swap_day
                        ),
                        None,
                    )
                    if not (m_row and s_row):
                        raise RuntimeError(f"equal_sum_swap could not find same-day-closed Mission & Sunset/Parkside pair on {swap_day}")
                    m_new_closed = (datetime.fromisoformat(str(m_row[3]).replace("Z", "")) - timedelta(seconds=1800)).strftime("%Y-%m-%dT%H:%M:%S.000")
                    s_new_closed = (datetime.fromisoformat(str(s_row[3]).replace("Z", "")) + timedelta(seconds=1800)).strftime("%Y-%m-%dT%H:%M:%S.000")
                    con.execute(f'UPDATE "{catalog}".sf_civic_raw.raw_311_cases SET closed_date = ? WHERE service_request_id = ?', [m_new_closed, str(m_row[0])])
                    con.execute(f'UPDATE "{catalog}".sf_civic_raw.raw_311_cases SET closed_date = ? WHERE service_request_id = ?', [s_new_closed, str(s_row[0])])
                    print(f"  [tick:equal_sum_swap] shifted same-day closed_date -1800s on Mission ({m_row[0]}) and +1800s on Sunset/Parkside ({s_row[0]}) on {swap_day}")
                elif args.tick == "empty_partition":
                    delete_day = args.delete_day
                    before = int(con.execute(
                        f'SELECT count(*) FROM "{catalog}".sf_civic_raw.raw_parking_transactions WHERE substring(session_start_dt, 1, 10) = ?',
                        [delete_day],
                    ).fetchone()[0])
                    if before == 0:
                        raise RuntimeError(f"empty_partition expected >0 rows on {delete_day}")
                    con.execute(
                        f'DELETE FROM "{catalog}".sf_civic_raw.raw_parking_transactions WHERE substring(session_start_dt, 1, 10) = ?',
                        [delete_day],
                    )
                    print(f"  [tick:empty_partition] deleted {before} raw_parking_transactions on {delete_day}")
                con.execute("COMMIT" if args.keep_derived else "CHECKPOINT")

            if not args.keep_derived:
                if tmp_wal.exists():
                    tmp_wal.unlink()
                wal_path = db_path.with_name(db_path.name + ".wal")
                tmp_path.replace(db_path)
                if wal_path.exists():
                    wal_path.unlink()
        except Exception:
            for leftover in (tmp_path, tmp_wal):
                if leftover.exists():
                    leftover.unlink()
            raise

    print(f"[load_duckdb] suite={resolved.name} done: {total:,d} rows in {db_path} ({time.monotonic() - t_all:.1f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
