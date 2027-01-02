"""Read one contest from a local SF Statement of Vote. See LOCAL_SOV.md for the layout.

This opt-in adapter never fetches data. Its output lives outside the reproducible
warehouse and must not be combined with district or county totals.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
from collections import Counter
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile

import pyarrow as pa
import pyarrow.parquet as pq

from ca_sov import read_sheet

DATA = Path(__file__).resolve().parents[1] / "data"


def _distinct(pairs: list[tuple[str, object]]) -> dict:
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate key in contest layout")
    return dict(pairs)


def _letters(n: int) -> str:
    result = ""
    while n:
        n, remainder = divmod(n - 1, 26)
        result = chr(65 + remainder) + result
    return result


def read_contest(source: Path, layout: Path, csv_export: Path | None = None) -> pa.Table:
    """Keep each reporting unit intact. Only an explicit, validated one-precinct mapping gets a foreign key."""
    document, instructions = source.read_bytes(), layout.read_bytes()
    config = json.loads(instructions, object_pairs_hook=_distinct)
    election = date.fromisoformat(config["election_date"])
    certified = date.fromisoformat(config["certified_date"])
    contest, choices = config["contest_code"], config["choices"]
    unit_column, units = config["unit_column"], config["units"]
    if certified < election or not units or len(choices) < 2:
        raise ValueError("check certification date, reporting units and choices")
    if any(not re.fullmatch(r"[A-Z][A-Z0-9_]*", code) for code in [contest, *choices]):
        raise ValueError("use uppercase contest and choice codes")
    columns = [unit_column, *(c["column"] for c in choices.values())]
    if len(set(columns)) != len(columns) or any(not re.fullmatch("[A-Z]+", col) for col in columns):
        raise ValueError("expected distinct Excel column letters")
    if any(type(c["total"]) is not int or c["total"] < 0 for c in choices.values()):
        raise ValueError("each choice needs its certified integer vote total")
    precinct_map = DATA / "raw/dev/raw_election_precincts.parquet"
    known = set(pq.read_table(precinct_map, columns=["prec_2022"])["prec_2022"].to_pylist())
    if any(not label.strip() or (key is not None and key not in known) for label, key in units.items()):
        raise ValueError("empty reporting unit or unknown 2022 precinct. Map consolidated or unmatched units to null.")

    evidence = {"source": document, "layout": instructions, "precinct_map": precinct_map.read_bytes()}
    if source.suffix.lower() == ".xlsx" and csv_export is None:
        rows = read_sheet(document, config.get("sheet"))
    elif source.suffix.lower() == ".pdf" and document.startswith(b"%PDF-") and csv_export is not None:
        evidence["csv"] = csv_export.read_bytes()
        reader = csv.reader(io.StringIO(evidence["csv"].decode("utf-8-sig")), strict=True)
        rows = [{_letters(i): cell.strip() for i, cell in enumerate(row, 1)} for row in reader]
    else:
        raise ValueError("provide a local XLSX, or the original PDF plus a reviewed --csv-export")

    seen: set[str] = set()
    totals: Counter[str] = Counter()
    records = []
    for row in rows:
        label = row.get(unit_column)
        if label not in units:
            continue
        if label in seen:
            raise ValueError("more than one row for a reporting unit. Use only the final counts.")
        seen.add(label)
        for choice, column in choices.items():
            value = row.get(column["column"], "")
            if not re.fullmatch(r"[0-9]+|[0-9]{1,3}(,[0-9]{3})+", value):
                raise ValueError("missing or non-integer vote count")
            votes = int(value.replace(",", ""))
            totals[choice] += votes
            records.append((election, certified, contest, label, units[label], choice, votes))
    if seen != units.keys() or any(totals[k] != c["total"] for k, c in choices.items()):
        raise ValueError("incomplete reporting units or vote totals differ from the certified statement")
    schema = pa.schema([
        ("election_date", pa.date32()), ("certified_date", pa.date32()), ("contest_code", pa.string()),
        ("reporting_unit", pa.string()), ("election_precinct_id", pa.string()), ("choice_code", pa.string()),
        ("votes", pa.int64()),
    ], metadata={f"{key}_sha256": hashlib.sha256(data).hexdigest() for key, data in evidence.items()})
    return pa.Table.from_arrays([pa.array(values, type=f.type) for f, values in zip(schema, zip(*records))], schema=schema)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("layout", type=Path)
    parser.add_argument("--csv-export", type=Path)
    args = parser.parse_args()
    table = read_contest(args.source, args.layout, args.csv_export)
    output = DATA / "local_sov" / f"{table['election_date'][0]}-{table['contest_code'][0]}.parquet"
    output.parent.mkdir(exist_ok=True)
    with NamedTemporaryFile(dir=output.parent) as temp:
        pq.write_table(table, temp.name)
        os.link(temp.name, output)  # A second import must never overwrite a certified file.
    print(f"Wrote {len(table)} vote counts to {output}, {table['election_precinct_id'].null_count} without a precinct")


if __name__ == "__main__":
    main()
