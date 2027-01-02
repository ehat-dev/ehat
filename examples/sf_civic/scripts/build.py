#!/usr/bin/env python3
"""Build the SF Civic warehouse in DuckDB: download the public data, load it, then run and test the dbt models.

    uv run python scripts/build.py                    # three months of data, every table
    uv run python scripts/build.py --suite transit    # only the tables and models the transit suite needs
    uv run python scripts/build.py --offline          # use the files already in data/raw
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

from pack_registry import load_packs
from source_coverage import resolve_date_window, source_dbt_vars
from suite_registry import resolve_suite

logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT_DIR / "scripts"


def _run(command: list[str], environment: dict[str, str] | None = None) -> None:
    logger.info("Running: %s", " ".join(command[:6]))
    subprocess.run(command, cwd=ROOT_DIR, check=True, env={**os.environ, **(environment or {})})


def build(preset: str, suite_name: str, offline: bool, db_path: Path) -> None:
    """Run each build step in order, stopping at the first failure."""
    suite = resolve_suite(suite_name)
    window = resolve_date_window(preset=preset)
    raw_dir = ROOT_DIR / "data" / "raw" / window.out_dir_name
    selection = ["--preset", preset, "--suite", suite_name]

    _run([sys.executable, str(SCRIPTS_DIR / "fetch_raw.py"), *selection, *(["--offline"] if offline else [])])
    _run([
        sys.executable, str(SCRIPTS_DIR / "source_coverage.py"), "--preset", preset, "--raw-dir", str(raw_dir),
    ])
    _run([
        sys.executable, str(SCRIPTS_DIR / "load_duckdb.py"), *selection,
        "--raw-dir", str(raw_dir), "--db-path", str(db_path),
    ])

    dbt_vars = {
        **source_dbt_vars(raw_dir, preset, suite.fetch_tables),
        "sf_civic_window_start": window.start_date,
        "sf_civic_window_end": window.end_date,
        "sf_civic_pack_geo_models": [model for pack in load_packs() for model in pack.geo_intermediate_models],
    }
    dbt_command = [
        str(Path(sys.executable).with_name("dbt")), "build", "--full-refresh",
        "--project-dir", "dbt_project", "--profiles-dir", "dbt_project",
        "--target", "duckdb", "--vars", json.dumps(dbt_vars),
    ]
    if suite.dbt_select_args:
        dbt_command += ["--indirect-selection", "cautious", "--select", *suite.dbt_select_args]
    _run(dbt_command, {"SF_CIVIC_DUCKDB_PATH": str(db_path)})
    logger.info("Built %s", db_path)


def main() -> None:
    """Read the command line and build."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--preset", default="dev", help="Date range from sources_manifest.yml (default: dev)")
    parser.add_argument("--suite", default="full", help="Group of tables from sources_manifest.yml (default: full)")
    parser.add_argument("--offline", action="store_true", help="Use only files already in data/raw")
    parser.add_argument("--db-path", type=Path, default=ROOT_DIR / "data" / "sf_civic.duckdb")
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    build(arguments.preset, arguments.suite, arguments.offline, arguments.db_path.resolve())


if __name__ == "__main__":
    main()
