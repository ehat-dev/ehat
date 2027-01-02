# Optional local city election results

The [warehouse build](./README.md) works without a local file. It uses DataSF for local measures through March 2024 and California’s official statements for statewide elections in 2024–2026. A precinct map alone cannot tell you how the precinct voted.

Use this adapter only if you already have an official San Francisco Department of Elections statement and permission to use it. It never makes an HTTP request. It reads one final contest table at a time, with one row per reporting unit and a column for each choice. A multi-page PDF needs a reviewed CSV export of that table. Check every unit and vote count against the original. The adapter records the PDF hash and checks the totals but cannot verify the transcription.

1. Follow the [build steps](./README.md#build-it) to fetch the 2022 precinct map. From `examples/sf_civic`, put local files in the ignored `data/local_sov/` directory.
2. Describe the actual file in a local JSON layout. Use an ISO election date and certification date from the official statement, a contest code such as `PROP_A` and choice codes such as `YES` and `NO`. Use uppercase codes and underscores. Supply certified totals independently of the precinct rows. The placeholders below describe the fields to replace.

   ```json
   {
     "election_date": "YYYY-MM-DD",
     "certified_date": "YYYY-MM-DD",
     "contest_code": "PROP_A",
     "unit_column": "A",
     "units": {
       "<exact reporting unit label>": "<verified prec_2022 as a string>",
       "<consolidated or unmatched unit label>": null
     },
     "choices": {
       "YES": {"column": "B", "total": "<replace with an integer>"},
       "NO": {"column": "C", "total": "<replace with an integer>"}
     }
   }
   ```

   Use Excel column letters for either format. For XLSX, set `"sheet"` if the table is on a later worksheet. List every reporting unit exactly once, including zero-vote units. Omit headings, subtotals and the grand total. Map a unit only if its boundary matches a single official 2022 precinct. Keep combined units intact with `null`. Never divide votes between precincts.
3. Run the command for the file you have.

   ```bash
   d=data/local_sov
   uv run --offline --frozen python scripts/sf_sov_local.py "$d/results.xlsx" "$d/layout.json"
   ```

   ```bash
   d=data/local_sov
   uv run --offline --frozen python scripts/sf_sov_local.py "$d/results.pdf" "$d/layout.json" --csv-export "$d/reviewed.csv"
   ```

The script checks every mapped label, count, precinct key and choice total before creating `data/local_sov/<date>-<contest>.parquet`. It refuses to replace an existing output. Keep the original documents, mapping and output local. File digests are in the Parquet metadata.

For an offline DuckDB analysis, read this file with `read_parquet` and left join `sf_civic_core.dim_election_precincts` on `election_precinct_id`. Report unmatched votes separately. Filter on `certified_date` for results available by a particular day. Keep city results separate from statewide counts. No local file enters snapshots, benchmarks, permissions or automatic builds.
