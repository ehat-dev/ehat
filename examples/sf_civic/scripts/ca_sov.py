"""San Francisco's part of the California Statement of Vote workbooks, one row per district and choice.

`fetch.elections` in the manifest names every workbook and what it must contain. A workbook that differs is
rejected, so no partial result is written. Candidate names are never returned or put in an error message.
"""

from __future__ import annotations

import hashlib
import io
import re
from collections import Counter
from datetime import date
from typing import TYPE_CHECKING, Any
from xml.etree import ElementTree
import zipfile

if TYPE_CHECKING:
    from pack_fetchers import FetchRequest

COUNTY = "San Francisco"
COUNTY_ID = "38"  # California SOS County Id (not the FIPS code)
# District labels in the county blocks of the statewide-contest workbooks
DISTRICT_LABELS = {
    "County Supervisorial": "supervisorial",
    "US Congressional": "congressional",
    "State Senate": "state_senate",
    "State Assembly": "assembly",
    "State Board of Equalization": "board_of_equalization",
}
# Section titles of the workbooks with one table per district race
RACE_TITLES = {
    "US_HOUSE": ("Congressional District", "congressional"),
    "STATE_SENATE": ("State Senate District", "state_senate"),
    "STATE_ASSEMBLY": ("Assembly District", "assembly"),
    "BOARD_OF_EQUALIZATION": ("Board of Equalization District", "board_of_equalization"),
}
_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"

Row = dict[str, str]  # column letters -> text, blank cells left out
Result = tuple[str, str, str, str, int]  # geography, number, contest, choice, votes


def workbook_key(url: str) -> str:
    """Keep the election and statement folders since several elections reuse the same filename."""
    return "/".join(url.split("/")[-3:])


def fetch_ca_sov(req: FetchRequest) -> dict[str, Any]:
    """Write every election in the manifest, whatever the preset window, and return the workbook digests."""
    # `pack_fetchers` imports this module to register it
    from pack_fetchers import download_cached

    settings = req.cfg["fetch"]
    rows: list[dict[str, str]] = []
    source_files: dict[str, str] = {}
    for election in settings["elections"]:
        county: dict[tuple[str, str], int] = {}
        district_totals: Counter[tuple[str, str, str]] = Counter()
        for book in election["workbooks"]:
            key = workbook_key(book["url"])
            section = key.split("/")[1]
            certified = date.fromisoformat(election["certified_dates"][section])
            if certified <= date.fromisoformat(election["election_date"]):
                raise ValueError(f"{req.name}: invalid certification date for {key}")
            if key in source_files:
                raise ValueError(f"{req.name}: repeated election workbook {key}")
            content = download_cached(req, book["url"], key.replace("/", "_")).read_bytes()
            source_files[key] = hashlib.sha256(content).hexdigest()
            try:
                sheet = read_sheet(content)
                if "county_measures" in book:
                    results = parse_county_measures(sheet, book["county_measures"])
                elif "county_offices" in book:
                    results = parse_county_offices(sheet, book, election["election_date"], settings["districts"])
                elif "races" in book:
                    results = parse_district_races(sheet, book["contest"], book["races"])
                else:
                    results = parse_statewide(sheet, book, settings["districts"])
            except (ValueError, LookupError, zipfile.BadZipFile, ElementTree.ParseError) as exc:
                raise RuntimeError(f"{req.name}: unexpected content in {key}: {exc}") from exc
            for district_type, district, contest, choice, votes in results:
                if district_type == "county":
                    county[contest, choice] = votes
                elif "races" not in book:
                    district_totals[district_type, contest, choice] += votes
                rows.append({
                    "result_id": "|".join((election["election_date"], contest, district_type, district, choice)),
                    "election_date": election["election_date"],
                    "certified_date": certified.isoformat(),
                    "district_type": district_type,
                    "district_number": district,
                    "district_vintage": election["district_vintage"][district_type],
                    "contest_code": contest,
                    "choice_code": choice,
                    "votes": str(votes),
                    "source_file": key.rsplit("/", 1)[-1],
                })
        # These statements include county-only write-ins. Compare the published
        # choices separately, never prorate the difference across districts.
        for (district_type, contest, choice), total in district_totals.items():
            if county.get((contest, choice)) != total:
                raise RuntimeError(
                    f"{req.name}: {election['election_date']} {district_type} {contest} {choice} "
                    "does not reconcile to the independent county statement"
                )
    if len({row["result_id"] for row in rows}) != len(rows):
        raise RuntimeError(f"{req.name}: two workbooks in the manifest hold the same contest")
    req.write_rows(rows)
    return {"source_files": source_files}


def read_sheet(content: bytes, name: str | None = None) -> list[Row]:
    """Non-empty rows with Excel column letters. The state publishes the statement on the first sheet."""
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        strings = []
        if "xl/sharedStrings.xml" in zf.namelist():
            strings = [_text(item) for item in ElementTree.fromstring(zf.read("xl/sharedStrings.xml"))]
        sheets = ElementTree.fromstring(zf.read("xl/workbook.xml")).findall(f"{_MAIN}sheets/{_MAIN}sheet")
        sheet = next((s for s in sheets if name is None or s.get("name") == name), None)
        if sheet is None:
            raise ValueError("election workbook is missing the requested worksheet")
        targets = {r.get("Id"): r.get("Target", "") for r in ElementTree.fromstring(zf.read("xl/_rels/workbook.xml.rels"))}
        target = targets[sheet.get(_REL_ID)]
        root = ElementTree.fromstring(zf.read(target[1:] if target.startswith("/") else f"xl/{target}"))
    rows = []
    for row in root.iter(f"{_MAIN}row"):
        cells = {}
        for cell in row.iter(f"{_MAIN}c"):
            value = cell.findtext(f"{_MAIN}v", "")
            if cell.get("t") == "s":
                value = strings[int(value)]
            elif cell.get("t") == "inlineStr":
                value = _text(cell)
            if value.strip():
                cells[re.sub(r"\d", "", cell.get("r", ""))] = value.strip()
        if cells:
            rows.append(cells)
    return rows


def _text(node: ElementTree.Element) -> str:
    return "".join(t.text or "" for t in node.iter(f"{_MAIN}t"))


def _counts(cells: Row, columns: list[str], label: str) -> list[int]:
    if list(cells) != columns or not all(re.fullmatch(r"[0-9]+", value) for value in cells.values()):
        raise ValueError(f"the row {label!r} does not have one whole number per choice")
    return [int(value) for value in cells.values()]


def _candidate_columns(header: list[Row]) -> list[str]:
    """Columns of a candidate table, whose header is one row of names above one row of parties."""
    if len(header) != 2 or list(header[0]) != list(header[1]):
        raise ValueError("the candidate header is not a row of names above a row of parties")
    return list(header[1])


def _measures(header: list[Row], numbers: list[str]) -> tuple[list[str], list[tuple[str, str]]]:
    titles, _, answers = header
    choices = [(f"PROP_{number}", choice) for number in numbers for choice in ("YES", "NO")]
    columns = list(answers)
    if (list(titles) != columns[::2] or list(titles.values()) != [f"Proposition {n}" for n in numbers]
            or [answer.upper() for answer in answers.values()] != [choice for _, choice in choices]):
        raise ValueError("the proposition numbers or yes/no columns differ from the manifest")
    return columns, choices


def parse_county_measures(sheet: list[Row], numbers: list[str]) -> list[Result]:
    columns, choices = _measures(sheet[:3], numbers)
    # The state total is an independent check even when no district supplement has been published.
    counties: dict[str, list[int]] = {}
    for row in sheet[3:]:
        label = row["A"]
        if label == "Percent":
            continue
        if label in counties:
            raise ValueError("repeated county or totals row in ballot statement")
        counties[label] = _counts({k: v for k, v in row.items() if k != "A"}, columns, label)
    totals = counties.pop("State Totals")
    if len(counties) != 58 or [sum(col) for col in zip(*counties.values())] != totals:
        raise ValueError("the 58 California counties must sum to the statewide results for every ballot choice")
    return [("county", COUNTY_ID, contest, choice, count) for (contest, choice), count in zip(choices, counties[COUNTY])]


def parse_county_offices(sheet: list[Row], book: dict[str, Any], election: str, districts: dict[str, list[str]]) -> list[Result]:
    """Read the SOS candidate export. Only office codes, column positions and vote counts leave the parser."""
    header = {"A": "Election Date", "C": "County Id", "D": "County Name", "F": "Contest Name",
              "J": "Write-in Flag", "M": "Vote Total"}
    if any(sheet[0].get(k) != v for k, v in header.items()):
        raise ValueError("unexpected county statement header")
    day = date.fromisoformat(election).strftime("%m/%d/%Y")
    races: dict[str, list[Row]] = {}
    for row in sheet[1:]:
        if row.get("D") != COUNTY:
            continue
        if row["C"] != COUNTY_ID or row["A"] != day or row["J"] not in ("N", "Y") or not row["M"].isdecimal():
            raise ValueError("unexpected county, date, write-in flag or vote count")
        races.setdefault(row["F"], []).append(row)

    results = []
    for name, (code, positions, write_ins) in book["county_offices"].items():
        groups = [("county", COUNTY_ID, name)]
        # The presidential primary also publishes congressional subtotals for two parties.
        if name in book.get("by_congress", {}):
            prefix = book["by_congress"][name]
            found = {label.removeprefix(prefix).lstrip("0"): [int(r["M"]) for r in voters]
                     for label, voters in races.items() if label.startswith(prefix)}
            _check_districts(found, districts["congressional"], "congressional")
            groups.extend(("congressional", n, f"{prefix}{int(n):02d}") for n in districts["congressional"])
        for kind, number, label in groups:
            counts = [int(row["M"]) for row in races[label] if row["J"] == "N"]
            other = [int(row["M"]) for row in races[label] if row["J"] == "Y"]
            if len(counts) != positions or len(other) != write_ins:
                raise ValueError(f"the number of positions or write-ins changed for {code}")
            for position, votes in enumerate(counts, start=1):
                results.append((kind, number, code, f"OPTION_{position}", votes))
            if other:
                results.append((kind, number, code, "WRITE_IN", sum(other)))
    return results


def parse_statewide(
    sheet: list[Row], book: dict[str, Any], districts: dict[str, list[str]]
) -> list[tuple[str, str, str, str, int]]:
    """(district type, district, contest, choice, votes) from the county's block of an all-districts workbook.

    Each district type divides the whole county, so its districts must add up to the block's county totals.
    """
    starts = [i for i, cells in enumerate(sheet) if cells.get("A") == f"{COUNTY} County"]
    if len(starts) != 1:
        raise ValueError(f"{len(starts)} blocks are titled {COUNTY} County")
    header = sheet[:next(i for i, cells in enumerate(sheet) if "A" in cells)]
    if "propositions" in book:
        columns, choices = _measures(header, book["propositions"])
    else:
        columns = _candidate_columns(header)
        if len(columns) != book["options"]:
            raise ValueError(f"{len(columns)} choices do not match the manifest")
        choices = [(book["contest"], f"OPTION_{i}") for i in range(1, len(columns) + 1)]

    totals: list[int] | None = None
    found: dict[str, dict[str, list[int]]] = {district_type: {} for district_type in districts}
    for cells in sheet[starts[0] + 1:]:
        label = cells.get("B", "")
        if "A" in cells or label == "Cities":
            break
        if label == "Percent":
            continue
        votes = _counts({c: v for c, v in cells.items() if c != "B"}, columns, label)
        if label == "County Totals" and totals is None:
            totals = votes
            continue
        name, _, number = label.rpartition(" ")
        district_type = DISTRICT_LABELS[name]
        if number in found[district_type]:
            raise ValueError(f"{label} is listed twice")
        found[district_type][number] = votes

    results = []
    for district_type, numbers in districts.items():
        _check_districts(found[district_type], numbers, district_type)
        if [sum(column) for column in zip(*found[district_type].values())] != totals:
            raise ValueError(f"the {district_type} districts do not add up to the county totals")
        for number in numbers:
            for (contest, choice), votes in zip(choices, found[district_type][number]):
                results.append((district_type, number, contest, choice, votes))
    return results


def _check_districts(found: dict[str, list[int]], expected: list[str], district_type: str) -> None:
    """The publisher also lists neighbouring districts in which the county has no voters, always with zeros."""
    with_votes = sorted((number for number, votes in found.items() if any(votes)), key=int)
    if with_votes != sorted(expected, key=int):
        raise ValueError(f"{district_type} districts with {COUNTY} votes are {with_votes}, the manifest has {expected}")


def parse_district_races(
    sheet: list[Row], contest: str, races: dict[str, int]
) -> list[tuple[str, str, str, str, int]]:
    """Same tuples from a workbook with one table per district and one row per county.

    A race with many candidates is split into tables stacked under one title; numbering continues across them.
    Each district is its own contest, because the first column of one district is not the candidate of another.
    Only tables that list the county are checked: a few others lack a party row or repeat the header.
    """
    found: dict[str, list[int]] = {}
    expected_title, district_type = RACE_TITLES[contest]
    number = ""
    header: list[Row] = []
    counties: list[tuple[str, Row]] = []
    for cells in sheet:
        label = cells.get("A", "")
        values = {c: v for c, v in cells.items() if c != "A"}
        title = re.fullmatch(r"([0-9]+)(?:st|nd|rd|th) (.+ District)", label)
        if title:
            if counties:
                raise ValueError(f"district {number} has no totals row")
            if title[2] != expected_title:
                raise ValueError(f"{contest}: expected {expected_title} headings in every section")
            number = title[1]
            if number in found:
                raise ValueError(f"district {number} is listed twice")
            found[number] = []
            header = []
        elif not label:
            header.append(values)
        elif label == "District Totals":
            if COUNTY in (names := [name for name, _ in counties]):
                if len(set(names)) != len(names):
                    raise ValueError(f"a county is listed twice in district {number}")
                columns = _candidate_columns(header)
                votes = [_counts(row, columns, name) for name, row in counties]
                if [sum(column) for column in zip(*votes)] != _counts(values, columns, label):
                    raise ValueError(f"the counties of district {number} do not add up to its totals")
                found[number] += votes[names.index(COUNTY)]
            header, counties = [], []
        elif label != "Percent":
            counties.append((label, values))
    if counties:
        raise ValueError(f"district {number} has no totals row")
    _check_districts(found, list(races), district_type)
    results = []
    for number, options in races.items():
        if len(found[number]) != options:
            raise ValueError(f"district {number} has {len(found[number])} choices, the manifest has {options}")
        for position, votes in enumerate(found[number], start=1):
            results.append((district_type, number, f"{contest}_{number}", f"OPTION_{position}", votes))
    return results
