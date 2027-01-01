#!/usr/bin/env python3
"""Load raw `sf_civic` Parquet datasets into local PostgreSQL 17 (`sf_civic_raw.*`) via COPY.

Supports:
  - Clean schema reset & high-speed psycopg COPY loading (identical raw string fidelity as ClickHouse/DuckDB).
  - `--as-of YYYY-MM-DD`: strict point-in-time clock-cursor replay via shared `arrow_io.build_as_of_arrow`.
  - `--tick equal_sum_swap|empty_partition`: dynamic surgical caching mutations matching ClickHouse & DuckDB.
"""

from __future__ import annotations

import argparse
import os
import re
import time
from functools import partial
from pathlib import Path
from typing import Any

import psycopg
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
        raise ValueError(f"Invalid Postgres identifier: {name!r}")
    return name


def load_table(cur: psycopg.Cursor, schema: str, table_name: str, arrow_tbl: pa.Table, *, keep_derived: bool) -> int:
    _validate_ident(schema)
    _validate_ident(table_name)
    cols = [_validate_ident(field.name) for field in arrow_tbl.schema]
    cols_ddl = ", ".join(f'"{c}" text' for c in cols)
    if keep_derived:
        # Keep the relation and its dependent staging views through the atomic reload.
        cur.execute(f'TRUNCATE TABLE "{schema}"."{table_name}"')
    else:
        cur.execute(f'DROP TABLE IF EXISTS "{schema}"."{table_name}" CASCADE')
        cur.execute(f'CREATE TABLE "{schema}"."{table_name}" ({cols_ddl})')
    if arrow_tbl.num_rows == 0:
        return 0

    cols_quoted = ", ".join(f'"{c}"' for c in cols)
    col_lists = [arrow_tbl.column(i).to_pylist() for i in range(len(cols))]
    # Use psycopg typed write_row (PostgreSQL TEXT COPY with automatic escaping so literal '\N' strings are never corrupted to NULL!)
    with cur.copy(f'COPY "{schema}"."{table_name}" ({cols_quoted}) FROM STDIN') as copy:
        for row_idx in range(arrow_tbl.num_rows):
            copy.write_row([None if col_lists[c][row_idx] is None else str(col_lists[c][row_idx]) for c in range(len(cols))])
    cur.execute(f'ANALYZE "{schema}"."{table_name}"')
    return arrow_tbl.num_rows


def apply_surgical_tick(cur: psycopg.Cursor, schema: str, tick: str, swap_day: str | None = None, delete_day: str | None = None) -> dict[str, Any]:
    """Apply targeted adversarial caching mutations onto loaded Postgres raw tables."""
    _validate_ident(schema)
    if tick == "equal_sum_swap":
        from datetime import datetime, timedelta
        cur.execute(
            f"""
            SELECT
                service_request_id,
                analysis_neighborhood,
                requested_datetime,
                closed_date,
                extract(epoch from (cast(replace(closed_date, 'T', ' ') as timestamp) - cast(replace(requested_datetime, 'T', ' ') as timestamp))) AS dur_sec
            FROM "{schema}".raw_311_cases
            WHERE substring(requested_datetime from 1 for 10) = %s
              AND substring(closed_date from 1 for 10) = %s
              AND analysis_neighborhood IN ('Mission', 'Sunset/Parkside')
              AND closed_date IS NOT NULL
              AND closed_date > requested_datetime
            ORDER BY analysis_neighborhood, dur_sec DESC, service_request_id
            """,
            (swap_day, swap_day),
        )
        rows = cur.fetchall()
        mission_row = next((r for r in rows if r[1] == "Mission" and r[4] is not None and float(r[4]) >= 3600), None)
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
        cur.execute(
            f'UPDATE "{schema}".raw_311_cases SET closed_date = %s WHERE service_request_id = %s',
            (m_new_closed, mission_id),
        )
        cur.execute(
            f'UPDATE "{schema}".raw_311_cases SET closed_date = %s WHERE service_request_id = %s',
            (s_new_closed, sunset_id),
        )
        print(f"  [tick:{tick}] shifted same-day closed_date -1800s on Mission ({mission_id}) and +1800s on Sunset/Parkside ({sunset_id}) on {swap_day}")
        return {"swap_day": swap_day, "mission_id": mission_id, "sunset_id": sunset_id, "delta_seconds": 1800}

    if tick == "empty_partition":
        cur.execute(
            f'SELECT count(*) FROM "{schema}".raw_parking_transactions WHERE substring(session_start_dt from 1 for 10) = %s',
            (delete_day,),
        )
        before = int(cur.fetchone()[0])
        if before == 0:
            raise RuntimeError(f"empty_partition expected >0 raw_parking_transactions on {delete_day} before deletion")
        cur.execute(
            f'DELETE FROM "{schema}".raw_parking_transactions WHERE substring(session_start_dt from 1 for 10) = %s',
            (delete_day,),
        )
        print(f"  [tick:{tick}] deleted {before} raw_parking_transactions on {delete_day}")
        return {"deleted_day": delete_day, "deleted_rows": before}
    raise ValueError(f"Unknown tick: {tick}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Load sf_civic Parquet datasets into local PostgreSQL 17")
    parser.add_argument(
        "--preset",
        choices=["dev", "medium", "full", "recent", "full_through_2026"],
        default="dev",
    )
    parser.add_argument("--start-date", default=None, help="Custom window start YYYY-MM-DD")
    parser.add_argument("--end-date", default=None, help="Custom window end YYYY-MM-DD (defaults to today when --start-date is set)")
    parser.add_argument("--suite", default="full")
    parser.add_argument("--sources", nargs="*", default=None)
    parser.add_argument("--raw-dir", type=Path, default=None)
    parser.add_argument("--schema", default="sf_civic_raw")
    parser.add_argument("--host", default=os.environ.get("SF_CIVIC_PG_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("SF_CIVIC_PG_PORT", "15432")))
    parser.add_argument("--dbname", default=os.environ.get("SF_CIVIC_PG_DBNAME", "sf_civic"))
    parser.add_argument("--user", default=os.environ.get("SF_CIVIC_PG_ADMIN_USER", "sf_civic_admin"))
    parser.add_argument("--password", default=os.environ.get("SF_CIVIC_PG_ADMIN_PASSWORD", "sf_civic_admin_dev"))
    parser.add_argument("--as-of", default=None)
    parser.add_argument("--tick", default=None, choices=["equal_sum_swap", "empty_partition"])
    parser.add_argument("--swap-day", default=None)
    parser.add_argument("--delete-day", default=None)
    parser.add_argument(
        "--strict-manifest",
        type=Path,
        default=None,
        help="Require every loaded Parquet SHA-256 to match this committed snapshots/manifest*.json inside LOCK_SH",
    )
    parser.add_argument("--keep-derived", action="store_true")
    args = parser.parse_args()
    swap_day, delete_day = default_tick_days(args.preset)
    args.swap_day = args.swap_day or swap_day
    args.delete_day = args.delete_day or delete_day

    _validate_ident(args.schema)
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
            raise SystemExit(f"Missing Parquet files in {raw_dir}: {', '.join(missing)}. Run fetch_raw.py --preset {args.preset} {hint} first.")
        validate_raw_dir_for_preset(
            raw_dir,
            args.preset,
            resolved.fetch_tables,
            start_date_override=win.start_date if is_custom_window else None,
            end_date_override=win.end_date if is_custom_window else None,
            strict_manifest=args.strict_manifest,
        )

        print(
            f"[load_postgres] target={args.host}:{args.port}/{args.dbname} schema={args.schema} "
            f"suite={resolved.name} preset={args.preset} as_of={as_of or 'ALL'} "
            f"tables={len(resolved.fetch_tables)} stubs={len(resolved.stub_tables)}"
        )

        with psycopg.connect(
            host=args.host,
            port=args.port,
            dbname=args.dbname,
            user=args.user,
            password=args.password,
            autocommit=False,
        ) as conn:
            with conn.cursor() as cur:
                # Ensure separate least-privilege non-superuser dbt role (`sf_civic`) exists with zero admin/BYPASSRLS rights
                dbt_user = _validate_ident(os.environ.get("SF_CIVIC_PG_DBT_USER", "sf_civic"))
                dbt_pw = os.environ.get("SF_CIVIC_PG_DBT_PASSWORD", "sf_civic_dev").replace("'", "''")
                cur.execute(
                    f"DO $$ BEGIN CREATE ROLE {dbt_user} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD '{dbt_pw}'; "
                    f"EXCEPTION WHEN duplicate_object THEN ALTER ROLE {dbt_user} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD '{dbt_pw}'; END $$;"
                )
                if not args.keep_derived:
                    for derived in (
                        "sf_civic_stg",
                        "sf_civic_core",
                        "sf_civic_marts",
                        "sf_civic_marts_safety",
                        "sf_civic_marts_mobility",
                        "sf_civic_marts_housing_econ",
                        "sf_civic_marts_exec",
                        "sf_civic_exports",
                    ):
                        cur.execute(f'DROP SCHEMA IF EXISTS "{derived}" CASCADE')
                cur.execute(f'CREATE SCHEMA IF NOT EXISTS "{args.schema}"')
                cur.execute(f'REVOKE ALL ON SCHEMA "{args.schema}" FROM PUBLIC')
                cur.execute(f'GRANT USAGE ON SCHEMA "{args.schema}" TO {dbt_user}')
                for sch in (
                    "sf_civic",
                    "sf_civic_stg",
                    "sf_civic_core",
                    "sf_civic_marts",
                    "sf_civic_marts_safety",
                    "sf_civic_marts_mobility",
                    "sf_civic_marts_housing_econ",
                    "sf_civic_marts_exec",
                ):
                    cur.execute(f'CREATE SCHEMA IF NOT EXISTS "{sch}" AUTHORIZATION {dbt_user}')
                    cur.execute(f'REVOKE ALL ON SCHEMA "{sch}" FROM PUBLIC')
                # `sf_civic_exports` is owned by admin (never dbt_user); builder writes exports, governed_ro reads them
                cur.execute('CREATE SCHEMA IF NOT EXISTS "sf_civic_exports"')
                cur.execute('REVOKE ALL ON SCHEMA "sf_civic_exports" FROM PUBLIC')
                cur.execute(f'REVOKE ALL ON SCHEMA "sf_civic_exports" FROM {dbt_user}')

                load = partial(load_table, cur, args.schema, keep_derived=args.keep_derived)
                for tname in resolved.fetch_tables:
                    t0 = time.monotonic()
                    p = raw_dir / f"{tname}.parquet"
                    arrow_tbl = build_as_of_arrow(tname, p, as_of)
                    n = load(tname, arrow_tbl)
                    total += n
                    print(f"  LOADED {args.schema}.{tname:26s} {n:8,d} rows ({time.monotonic() - t0:4.2f}s)")

                for tname in resolved.stub_tables:
                    load(tname, empty_arrow_table(tname))
                if resolved.stub_tables:
                    print(f"  STUBS  created {len(resolved.stub_tables)} empty 0-row tables")

                load(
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
                load("_sf_civic_precinct_assignments", assignments)
                print(f"  LOADED {args.schema}._sf_civic_precinct_assignments {assignments.num_rows:,d} rows")
                cov_n = load(
                    "_sf_civic_source_coverage",
                    compute_coverage(
                        raw_dir,
                        stub_tables=resolved.stub_tables,
                        requested_start=win.start_date,
                        requested_end=win.end_date,
                        preset=win.preset,
                    ),
                )
                print(f"  LOADED {args.schema}._sf_civic_source_coverage {cov_n:6,d} rows")

                cur.execute(f'GRANT SELECT ON ALL TABLES IN SCHEMA "{args.schema}" TO {dbt_user}')
                if args.tick:
                    apply_surgical_tick(cur, args.schema, args.tick, args.swap_day, args.delete_day)
            conn.commit()

    print(f"[load_postgres] done: {total:,d} rows loaded in {time.monotonic() - t_all:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
