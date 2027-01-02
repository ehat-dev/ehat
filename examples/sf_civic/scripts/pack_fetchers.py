"""Fetchers for source-pack kinds that are not plain Socrata tables, dispatched by manifest `kind`."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import csv
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import fcntl
import hashlib
import io
import os
from pathlib import Path
import re
from typing import Any, Callable
from urllib.parse import urljoin
import zipfile
from zoneinfo import ZoneInfo

import duckdb
import httpx

from ca_sov import fetch_ca_sov
from fetch_raw import get_raw_schema_columns, http_get_with_retry, rows_to_parquet
from socrata_snapshot import SocrataSnapshot
from source_coverage import bart_file_periods, empty_allowed


@dataclass(frozen=True)
class FetchRequest:
    name: str
    cfg: dict[str, Any]  # full manifest entry; fetcher settings are under `fetch`
    preset_name: str  # under a custom date window, still the `--preset` whose rules apply
    start_date: str  # resolved window, inclusive YYYY-MM-DD
    end_date: str
    out_path: Path
    client: httpx.Client
    cache_dir: Path  # shared by every source in this run and deleted afterwards
    is_custom_window: bool

    def write_rows(self, rows: list[dict[str, Any]]) -> None:
        """Write the manifest `columns` of `rows` to `out_path` as strings; other keys are dropped."""
        rows_to_parquet(
            rows,
            get_raw_schema_columns(self.name),
            self.out_path,
            allow_empty=empty_allowed(self.cfg, "custom" if self.is_custom_window else self.preset_name),
        )


# Writes `out_path` and returns extra receipt fields: digests of downloaded files go under `source_files` as
# {file name: sha256} (required for `fetch_raw.SOURCE_FILE_KINDS`), days without a file yet under `unpublished_days`.
PackFetcher = Callable[[FetchRequest], dict[str, Any]]


def download_cached(req: FetchRequest, url: str, file_name: str) -> Path:
    """Download `url` once per run; sources fetched in parallel from the same file wait for the first one."""
    req.cache_dir.mkdir(parents=True, exist_ok=True)
    path = req.cache_dir / file_name
    with path.with_name(f"{file_name}.lock").open("w") as lock_fh:
        fcntl.flock(lock_fh, fcntl.LOCK_EX)
        if not path.exists():
            tmp_path = path.with_name(f"{file_name}.tmp")
            tmp_path.write_bytes(http_get_with_retry(req.client, url).content)
            os.replace(tmp_path, path)
    return path


def fetch_bart_od(req: FetchRequest) -> dict[str, Any]:
    """Hourly BART origin-destination files, as station pairs or as a station-hour rollup of every row."""
    fetch = req.cfg["fetch"]
    index_url = fetch["index_url"]
    listed = {
        href.rsplit("/", 1)[-1]: urljoin(index_url, href)
        for href in re.findall(r'href="([^"]+)"', download_cached(req, index_url, "bart_od_index.html").read_text())
    }
    paths, header_flags = [], []
    for file_name, url, has_header in _bart_od_files(fetch["file_patterns"], listed, req.start_date, req.end_date):
        paths.append(download_cached(req, url, file_name))
        header_flags.append(has_header)
    with duckdb.connect() as con:
        con.execute("CREATE TABLE od (file_date DATE, hour INTEGER, origin VARCHAR, destination VARCHAR, trips BIGINT)")
        for path, has_header in zip(paths, header_flags):
            source = str(path)
            if path.suffix == ".zip":
                # Extracted under a name of our own: the archive's member name is never used as a path
                csv_path = req.cache_dir / f"{path.stem}.{req.name}.csv"
                with zipfile.ZipFile(path) as zf:
                    (member,) = [m for m in zf.namelist() if m.endswith(".csv")]
                    csv_path.write_bytes(zf.read(member))
                source = str(csv_path)
            if has_header:
                with open(source, encoding="utf-8-sig", newline="") as fh:
                    header = next(csv.reader(fh))
                if header != fetch["header"]:
                    raise RuntimeError(f"{path.name}: unexpected header {header}")
            con.execute(
                "INSERT INTO od SELECT * FROM read_csv(?, auto_detect = false, delim = ',', header = ?, "
                "columns = {'file_date': 'DATE', 'hour': 'INTEGER', 'origin': 'VARCHAR', 'destination': 'VARCHAR', "
                "'trips': 'BIGINT'})",
                [source, has_header],
            )
        bad_hours = con.execute("SELECT DISTINCT hour FROM od WHERE hour IS NULL OR hour NOT BETWEEN 0 AND 26").fetchall()
        if bad_hours:
            raise RuntimeError(f"{req.name}: hours outside 0..26 in the BART files: {sorted(bad_hours, key=str)}")
        # From 2025 hours 24..26 are 00:00..02:00 of the next calendar day; earlier files stop at 23
        con.execute(
            """
            CREATE TABLE trips AS
            SELECT exit_date, exit_hour,
                   exit_date - CASE WHEN exit_hour <= 2 THEN 1 ELSE 0 END AS service_date,
                   origin, destination, trips
            FROM (
                SELECT file_date + CASE WHEN hour >= 24 THEN 1 ELSE 0 END AS exit_date, hour % 24 AS exit_hour,
                       origin, destination, trips
                FROM od
            ) t
            WHERE exit_date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)
            """,
            [req.start_date, req.end_date],
        )
        # Check rollover against elapsed hours in the original file before applying
        # any station filters. A daily or monthly total alone misses shifted trips.
        shifted = con.execute(
            """
            WITH published AS (
                SELECT file_date + hour * INTERVAL 1 HOUR AS ts, sum(trips) AS total
                FROM od GROUP BY 1
            ), normalized AS (
                SELECT exit_date + exit_hour * INTERVAL 1 HOUR AS ts, sum(trips) AS total
                FROM trips GROUP BY 1
            )
            SELECT count(*) FROM published p FULL JOIN normalized n USING (ts)
            WHERE CAST(ts AS DATE) BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)
              AND p.total IS DISTINCT FROM n.total
            """,
            [req.start_date, req.end_date],
        ).fetchone()[0]
        if shifted:
            raise RuntimeError(f"{req.name}: {shifted} exit hours disagree with the BART files")
        rule = (fetch.get("preset_rule") or {}).get(req.preset_name)
        key = "strftime(exit_date, '%Y-%m-%d') || 'T' || lpad(CAST(exit_hour AS VARCHAR), 2, '0') || '|' || "
        if "station_code" in req.cfg["columns"]:
            sql = f"""
                SELECT {key}station_code AS station_hour_id, exit_date, exit_hour, service_date, station_code,
                       CAST(SUM(entries) AS BIGINT) AS entries, CAST(SUM(exits) AS BIGINT) AS exits
                FROM (
                    SELECT exit_date, exit_hour, service_date, origin AS station_code, trips AS entries, 0 AS exits FROM trips
                    UNION ALL
                    SELECT exit_date, exit_hour, service_date, destination, 0, trips FROM trips
                ) s
                {f"WHERE {rule}" if rule else ""}
                GROUP BY exit_date, exit_hour, service_date, station_code
                ORDER BY exit_date, exit_hour, station_code
            """
        else:
            sql = f"""
                SELECT {key}origin_station || '|' || destination_station AS od_hour_id, *
                FROM (
                    SELECT exit_date, exit_hour, service_date, origin AS origin_station,
                           destination AS destination_station, trips AS trip_count
                    FROM trips
                ) p
                {f"WHERE {rule}" if rule else ""}
                ORDER BY exit_date, exit_hour, origin_station, destination_station
            """
        cursor = con.execute(sql)
        names = [d[0] for d in cursor.description]
        req.write_rows([dict(zip(names, row)) for row in cursor.fetchall()])
    files = {path.name: _file_sha256(path) for path in paths}
    periods = bart_file_periods(fetch["file_patterns"], date.fromisoformat(req.start_date), date.fromisoformat(req.end_date))
    pending = [first.isoformat() for first, _, names in periods if set(names).isdisjoint(files)]
    return {"source_files": files, "unpublished_months": pending}


def _bart_od_files(
    patterns: dict[str, str], listed: dict[str, str], start_date: str, end_date: str
) -> list[tuple[str, str, bool]]:
    """(file name, url, has header row) for every published file that can hold rows of the window.

    A month's file runs past its last midnight, so the month before the window is read too. A missing file answers
    403, so names come from the publisher's index; only periods after its newest file may be absent.
    """
    start = date.fromisoformat(start_date)
    end = date.fromisoformat(end_date)
    out: list[tuple[str, str, bool]] = []
    absent = []
    for first, _, names in bart_file_periods(patterns, start, end):
        found = next((n for n in names if n in listed), None)
        if found is None:
            if len(names) == 1:
                raise RuntimeError(f"BART file index has no {names[0]}")
            absent.append(first)
        elif absent:
            raise RuntimeError(f"BART file index is missing {absent} before {found}")
        else:
            out.append((found, listed[found], len(names) > 1))
    if not out:
        raise RuntimeError(f"BART publishes no file for {start_date}..{end_date}")
    return out


def fetch_bart_stations(req: FetchRequest) -> dict[str, Any]:
    """Station rows of the GTFS `stops.txt` in BART's schedule feed."""
    fetch = req.cfg["fetch"]
    path = download_cached(req, req.cfg["url"], "bart_gtfs.zip")
    stops = req.cache_dir / f"{req.name}.csv"
    with zipfile.ZipFile(path) as zf:
        stops.write_bytes(zf.read(fetch["member"]))
    with duckdb.connect() as con:
        cursor = con.execute(
            f"SELECT {', '.join(req.cfg['columns'])} FROM read_csv(?, header = true, all_varchar = true) "
            f"WHERE {fetch['row_filter']} ORDER BY stop_id",
            [str(stops)],
        )
        req.write_rows([dict(zip(req.cfg["columns"], row)) for row in cursor.fetchall()])
    return {"source_files": {path.name: _file_sha256(path)}}


def _file_sha256(path: Path) -> str:
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def fetch_usgs_fdsn(req: FetchRequest) -> dict[str, Any]:
    """USGS event catalog. Window bounds are local calendar days, so they are converted to the UTC the API takes."""
    settings = req.cfg["fetch"]
    tz = ZoneInfo(settings["window_timezone"])

    def utc(local: datetime) -> str:
        return local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]

    params = dict(settings["params"])
    params["starttime"] = utc(datetime.combine(date.fromisoformat(req.start_date), time.min, tz))
    next_day = date.fromisoformat(req.end_date) + timedelta(days=1)
    params["endtime"] = utc(datetime.combine(next_day, time.min, tz) - timedelta(milliseconds=1))
    text = http_get_with_retry(req.client, req.cfg["url"], params=params).text
    reader = csv.DictReader(io.StringIO(text))
    if not {"id", "time", "magType"} <= set(reader.fieldnames or ()):
        raise RuntimeError(f"{req.name}: unexpected USGS CSV header")
    events = list(reader)
    if len(events) >= int(params["limit"]):
        raise RuntimeError(f"{req.name}: {len(events)} events reached the request limit; narrow the window")
    if len({e["id"] for e in events}) != len(events):
        raise RuntimeError(f"{req.name}: duplicate event ids in the USGS response")
    renamed = {"event_time": "time", "mag_type": "magType"}
    req.write_rows([
        {col: (e.get(renamed.get(col, col)) or None) for col in req.cfg["columns"]}
        for e in events
    ])
    return {}


def fetch_socrata_query(req: FetchRequest) -> dict[str, Any]:
    """Run the SoQL in `fetch.soql`, which aggregates on the server, and page through its result.

    `fetch.partition_by` lists source columns; each combination of their values is queried on its own. A page of a
    grouped query repeats the whole aggregation, so one query over several years can outlast the read timeout.
    Rows are written only if they add up to `fetch.totals_soql` on the same copy of the data and every group
    has at least `fetch.min_group.at_least` in `fetch.min_group.column`.
    """
    fetch = req.cfg["fetch"]
    preset_where = req.cfg["preset_where"][req.preset_name]
    snapshot = SocrataSnapshot(req.name)

    def query(soql: str, where: str = preset_where) -> list[dict[str, Any]]:
        # Out-of-date answers come in runs, so this needs more attempts than a plain table read
        resp = http_get_with_retry(
            req.client, req.cfg["url"], params={"$query": soql.replace("{where}", where)}, max_attempts=10
        )
        snapshot.observe(resp.headers.get("Last-Modified"))
        return resp.json()

    def matches(column: str, value: str | None) -> str:
        return f"{column} is null" if value is None else "{}='{}'".format(column, value.replace("'", "''"))

    totals = query(fetch["totals_soql"])[0]
    wheres = [preset_where]
    if partition_by := fetch.get("partition_by"):
        cols = ",".join(partition_by)
        wheres = []
        seen_partitions: set[str] = set()
        while True:
            parts = query(f"select {cols},count(*) as n where {{where}} group by {cols} order by {cols} "
                          f"limit 1000 offset {len(wheres)}")
            for part in parts:
                clause = " and ".join([f"({preset_where})", *(matches(c, part.get(c)) for c in partition_by)])
                if clause in seen_partitions:
                    raise RuntimeError(f"{req.name}: repeated Socrata partition")
                seen_partitions.add(clause)
                wheres.append(clause)
            if len(parts) < 1000:
                break

    page_size = 10000

    def fetch_partition(where: str) -> list[dict[str, Any]]:
        part: list[dict[str, Any]] = []
        seen_keys: set[tuple[Any, ...]] = set()
        while True:
            page = query(fetch["soql"].replace("{limit}", str(page_size)).replace("{offset}", str(len(part))), where)
            for row in page:
                key = tuple(row.get(c) for c in req.cfg["primary_key"])
                if key in seen_keys:
                    raise RuntimeError(f"{req.name}: repeated primary key in Socrata page at offset {len(part)}")
                seen_keys.add(key)
            part.extend(page)
            if len(page) < page_size:
                return part

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = [row for part in pool.map(fetch_partition, wheres) for row in part]
    seen: set[tuple[Any, ...]] = set()
    for row in rows:
        if undeclared := sorted(set(row) - set(req.cfg["columns"])):
            raise RuntimeError(f"{req.name}: the query returned undeclared column(s) {undeclared}")
        key = tuple(row.get(c) for c in req.cfg["primary_key"])
        if key in seen:
            raise RuntimeError(f"{req.name}: primary key {key} returned twice; unstable pagination")
        seen.add(key)
    if min_group := fetch.get("min_group"):
        small = sum(int(row.get(min_group["column"]) or 0) < min_group["at_least"] for row in rows)
        if small:
            raise RuntimeError(
                f"{req.name}: {small} group(s) have {min_group['column']} below {min_group['at_least']}; nothing was stored"
            )
    for name, total in totals.items():
        got = sum((Decimal(row.get(name) or "0") for row in rows), Decimal(0))
        if got != Decimal(total):
            raise RuntimeError(f"{req.name}: {name} adds up to {got}, the source total is {total}")
    req.write_rows(rows)
    return {}


PACK_FETCHERS: dict[str, PackFetcher] = {
    "ca_sov": fetch_ca_sov,
    "socrata_query": fetch_socrata_query,
    "bart_od": fetch_bart_od,
    "bart_stations": fetch_bart_stations,
    "usgs_fdsn": fetch_usgs_fdsn,
}
