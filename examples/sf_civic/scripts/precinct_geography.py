#!/usr/bin/env python3
"""Assign street blocks and assessor parcels to the 2022 election precinct that contains them.

Points come from the parcel, street centreline and address (EAS) reference snapshots. Permits, inspections
and pipelines also publish parcel points, but which parcels they cover depends on when a record was filed, so an `--as-of`
load would learn from later records.
"""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from collections.abc import Collection, Iterable
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

SCHEMA = pa.schema([
    ("point_kind", pa.string()),
    ("point_key", pa.string()),
    ("election_precinct_id", pa.string()),
    ("assignment_method", pa.string()),
])

# The precinct map is published to 6 decimals, about 0.1 m. Precinct lines follow street centrelines, so within that distance
# rounding alone would decide the side.
BOUNDARY_TOLERANCE = 1e-6
GRID_CELL = 0.001

WHITESPACE = " \t\n\r"
NUMBER = re.compile(r"-?([0-9]+(\.[0-9]+)?|\.[0-9]+)([eE][+-]?[0-9]{1,3})?")
# Same pattern as the dbt macro property_is_parcel. Block 0000 is a placeholder shared by unrelated addresses.
PARCEL = re.compile(r"(?!0000)[0-9]{4}[A-Z]?[0-9]{3}[A-Z]?")

Point = tuple[float, float]
Assignment = tuple[str, str, str | None, str]
Edge = tuple[float, float, float, float]


def _text(value: str | None) -> str:
    return (value or "").strip(WHITESPACE)


def _parcel(value: str | None) -> str:
    """Keep leading zeros and letter suffixes, as in dbt's parcel_normalize."""
    return _text(value).upper().replace("-", "")


def _integer(value: str | None) -> str | None:
    """Decimal text without leading zeros, like casting the dbt macro to_int back to text."""
    text = re.sub(r"\.0+$", "", _text(value))
    return str(int(text)) if re.fullmatch(r"-?[0-9]+", text) else None


def _point(lat: str | None, lon: str | None) -> Point | None:
    lat, lon = _text(lat), _text(lon)
    if not (NUMBER.fullmatch(lat) and NUMBER.fullmatch(lon)):
        return None
    point = float(lon), float(lat)
    return point if all(map(math.isfinite, point)) else None


def _cell(value: float) -> int:
    return math.floor(value / GRID_CELL)


class PrecinctMap:
    """Point lookup over (precinct id, supervisor district, GeoJSON Polygon or MultiPolygon text) rows."""

    def __init__(self, precincts: Iterable[tuple[str, str | None, str]]) -> None:
        self.districts: dict[str, str | None] = {}
        self._cells: dict[tuple[int, int], list[tuple[str, list[Edge]]]] = defaultdict(list)
        self._found: dict[Point, list[str]] = {}
        for precinct_id, district, geojson in precincts:
            if not precinct_id or precinct_id in self.districts:
                raise ValueError(f"raw_election_precincts: blank or repeated precinct id {precinct_id!r}")
            self.districts[precinct_id] = district
            self._index(precinct_id, self._edges(precinct_id, geojson))

    @staticmethod
    def _edges(precinct_id: str, geojson: str) -> list[Edge]:
        """Edges of every ring. Counting crossings over all of them together leaves holes outside."""
        shape = json.loads(geojson) if _text(geojson) else {}
        if shape.get("type") not in ("Polygon", "MultiPolygon"):
            raise ValueError(f"raw_election_precincts: precinct {precinct_id} has no polygon")
        polygons = shape["coordinates"] if shape["type"] == "MultiPolygon" else [shape["coordinates"]]
        edges = [
            (float(a[0]), float(a[1]), float(b[0]), float(b[1]))
            for polygon in polygons
            for ring in polygon
            for a, b in zip(ring, [*ring[1:], ring[0]])
            if a[:2] != b[:2]
        ]
        if not edges:
            raise ValueError(f"raw_election_precincts: precinct {precinct_id} has no polygon")
        return edges

    def _index(self, precinct_id: str, edges: list[Edge]) -> None:
        """Store with each grid cell the edges a point in it can touch, or cross with a ray towards higher longitude."""
        tol = BOUNDARY_TOLERANCE
        max_x = _cell(max(max(e[0], e[2]) for e in edges) + tol)
        min_x = _cell(min(min(e[0], e[2]) for e in edges) - tol)
        by_cell: dict[tuple[int, int], list[Edge]] = defaultdict(list)
        for edge in edges:
            x1, y1, x2, y2 = edge
            for cy in range(_cell(min(y1, y2) - tol), _cell(max(y1, y2) + tol) + 1):
                for cx in range(min_x, min(max_x, _cell(max(x1, x2) + tol)) + 1):
                    by_cell[cx, cy].append(edge)
        for cell, cell_edges in by_cell.items():
            self._cells[cell].append((precinct_id, cell_edges))

    def _candidates(self, point: Point) -> list[str]:
        """Precincts that contain the point or have it on their boundary, lowest id first."""
        if point not in self._found:
            cell = _cell(point[0]), _cell(point[1])
            self._found[point] = sorted(p for p, edges in self._cells.get(cell, ()) if _covers(edges, *point))
        return self._found[point]

    def locate(self, point: Point, district: str | None) -> tuple[str | None, str]:
        """Keep the outcome of each usable point, including an unresolved point.

        A district can disambiguate a shared edge only when exactly one of the
        touching polygons belongs to it. A missing point has no lookup row.
        """
        candidates = self._candidates(point)
        if not candidates:
            return None, "_outside"
        if len(candidates) == 1:
            return candidates[0], ""
        matches = [p for p in candidates if district and self.districts[p] == district]
        return (matches[0], "_boundary") if len(matches) == 1 else (None, "_ambiguous")


def _covers(edges: list[Edge], x: float, y: float) -> bool:
    inside = False
    tol = BOUNDARY_TOLERANCE
    for x1, y1, x2, y2 in edges:
        low, high = (y1, y2) if y1 < y2 else (y2, y1)
        if y < low - tol or y > high + tol:
            continue
        dx, dy = x2 - x1, y2 - y1
        along = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
        if math.hypot(x1 + along * dx - x, y1 + along * dy - y) <= tol:
            return True
        # Half-open in latitude, so a ray through a shared vertex counts one crossing.
        if low <= y < high and x < x1 + (y - y1) * dx / dy:
            inside = not inside
    return inside


def _read(raw_dir: Path, table: str, columns: list[str]) -> Iterable[tuple[str | None, ...]]:
    data = pq.read_table(raw_dir / f"{table}.parquet", columns=columns)
    return zip(*(data.column(c).to_pylist() for c in columns))


def _block_point(mid: Point | None, start: Point | None, end: Point | None) -> tuple[Point, str] | None:
    """An endpoint is an intersection where up to four precincts meet, so halfway between both comes before either one."""
    if mid:
        return mid, "block_midpoint"
    if start and end:
        return ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2), "block_endpoints"
    return (start or end, "block_endpoint") if start or end else None


def _block_rows(raw_dir: Path, precincts: PrecinctMap) -> Iterable[Assignment]:
    columns = ["cnn", "supervisor_district", "mid_lat", "mid_lon", "from_lat", "from_lon", "to_lat", "to_lon"]
    seen: set[str] = set()
    for cnn, district, *coordinates in _read(raw_dir, "raw_street_blocks", columns):
        key = _integer(cnn)
        if key is None:
            continue
        if key in seen:
            raise ValueError(f"raw_street_blocks: repeated cnn {key}")
        seen.add(key)
        chosen = _block_point(*(_point(*coordinates[i : i + 2]) for i in (0, 2, 4)))
        if chosen:
            precinct, suffix = precincts.locate(chosen[0], _integer(district))
            yield "block", key, precinct, chosen[1] + suffix


def _parcel_rows(
    raw_dir: Path, precincts: PrecinctMap, selected: Collection[str]
) -> Iterable[Assignment]:
    """Use the official centroid where possible. Only dbt knows which tenant owns each fallback address."""
    located: set[str] = set()
    if "raw_parcel_locations" in selected:
        columns = ["blklot", "supervisor_district", "centroid_latitude", "centroid_longitude"]
        for parcel, district, lat, lon in _read(raw_dir, "raw_parcel_locations", columns):
            key, point = _parcel(parcel), _point(lat, lon)
            if point is None or not PARCEL.fullmatch(key):
                continue
            if key in located:
                raise ValueError("raw_parcel_locations: repeated parcel number")
            located.add(key)
            precinct, suffix = precincts.locate(point, _integer(district))
            yield "parcel", key, precinct, "parcel_centroid" + suffix

    if "raw_addresses" not in selected:
        return
    # Assign the address itself. Combining by parcel here could give one tenant another tenant's location.
    columns = ["eas_address_id", "parcel_number", "supdistpad", "latitude", "longitude"]
    for address, parcel, district, lat, lon in _read(raw_dir, "raw_addresses", columns):
        key = _parcel(parcel)
        if key in located or not PARCEL.fullmatch(key):
            continue
        address_id = _integer(address)
        point = _point(lat, lon)
        if point is not None and address_id is not None:
            precinct, suffix = precincts.locate(point, _integer(district))
            yield "address", address_id, precinct, "address" + suffix


def build_precinct_assignments(raw_dir: Path, selected: Collection[str]) -> pa.Table:
    """One row per (point_kind, point_key) with a usable point, sorted by both.

    `selected` holds the raw tables being loaded. Files left in `raw_dir` by another suite are never read. Without
    precincts the table is empty, and unresolved points have a null precinct so a downstream fallback cannot replace them.
    """
    rows: list[Assignment] = []
    if "raw_election_precincts" in selected:
        precincts = PrecinctMap(
            (_text(precinct_id), _integer(district), geojson)
            for precinct_id, district, geojson in _read(
                raw_dir, "raw_election_precincts", ["prec_2022", "supe22", "the_geom"]
            )
        )
        if "raw_street_blocks" in selected:
            rows.extend(_block_rows(raw_dir, precincts))
        rows.extend(_parcel_rows(raw_dir, precincts, selected))
    rows.sort()
    columns = zip(*rows) if rows else ([] for _ in SCHEMA)
    return pa.table([pa.array(c, type=pa.string()) for c in columns], schema=SCHEMA)
