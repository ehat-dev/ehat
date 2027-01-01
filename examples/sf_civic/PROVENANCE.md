# `sf_civic` Open-Data & Licensing Provenance (`examples/sf_civic/PROVENANCE.md`)

All datasets in `sf_civic` are fetched on demand directly from authoritative public internet URLs defined in [`sources_manifest.yml`](./sources_manifest.yml) into the gitignored [`data/raw/`](./data/raw/) cache (reconciled against Socrata `SELECT count(*)` within `max(10, 0.05%)`, checked for repeated pages, using explicit `httpx.Timeout` settings of `30s` connect / `120s` read [`DEFAULT_HTTP_TIMEOUT`, write/pool `30s`] for Socrata API pages, NOAA weather requests & Bay Wheels ZIP downloads and `30s` connect / `30s` read [`SHORT_HTTP_TIMEOUT`] for Bay Wheels S3 XML listings, staged and validated—including on custom `--start-date`/`--end-date` windows within the `dim_time_spine` / `dim_time_spine_hourly` supported bounds **`2023-12-01..2028-12-31`** enforced fail-fast by `scripts/source_coverage.py`—before Ctrl-C-safe atomic publication of Parquets, `_fetch_receipt.json`, `_source_coverage.json`, and `_sf_civic_source_coverage.parquet` with rollback inside exclusive `flock` `LOCK_EX` on `.fetch.lock`). Across all 3 warehouse loaders (`load_duckdb.py`, `load_clickhouse.py`, `load_postgres.py`), `scripts/arrow_io.py` acquires a matching shared `flock` (`LOCK_SH`) on `<raw_dir>/.fetch.lock` binding per-file receipt SHA-256 verification, optional `--strict-manifest` verification against committed `snapshots/manifest*.json`, and Parquet reads to a single consistent published generation against concurrent `fetch_raw.py` publishes; `load_source_coverage_arrow()` falls back to computing coverage in memory via `source_coverage.compute_coverage()` if `_sf_civic_source_coverage.parquet` is absent, while light-suite `_sf_civic_source_coverage` rewrites suite-excluded stub tables to `present=False, row_count=0, partial_reason='stub_excluded_by_suite'`. Downloaded datasets are verified against Arrow schema, provenance, complete ISO timestamps & strict calendar dates, `collision_time` bounds, exact `compat.sql` fixed-point monetary grammar & plausibility bounds on parking & building permits, staging cast-loss & completeness bounds, keyless parking null/zero/duplicate-page integrity, all-NULL weather measurement row validation across all 5 weather measurement columns (`0` allowed on pinned presets; `0` interior/leading and `<= 14` trailing combined lag days on custom windows), per-month row floors, bounded `<= 3`-day internet endpoint drift, `<= 14`-day max-gap ceiling, row-level sampling predicates, mandatory 311 carry-in coverage, Bay Wheels monthly cap (`capped`, `deduped_rows`) & archive SHA-256 provenance, raw PK uniqueness across all declared keys, zero-email PII, and SHA-256 fingerprints in [`snapshots/manifest.json`](./snapshots/manifest.json) (`dev`: **1,253,719 rows**), [`snapshots/manifest.full.json`](./snapshots/manifest.full.json) (`full`: **10,706,956 rows**), and [`snapshots/manifest.recent.json`](./snapshots/manifest.recent.json) (`recent` 2026: **1,909,311 rows**) via `scripts/verify_snapshot.py` (`schema_version: 3`; exits `3` with `VERIFY_SNAPSHOT_REASON=HASH_DRIFT_ONLY` in `strict-sha256` mode only when all structural/data/monetary/PK/PII checks pass and only SHA-256 bytes drifted). Zero raw upstream data or personal PII is committed to this repository. The historical `medium` and `full` windows end before Q3 2026. `verify_snapshot.py --check-dev-in-full` tests key and multiset containment for all 47 dev sources against `full_through_2026`. DataSF may revise live records between captures. Also supports `full_through_2026` (`2024-01-01..2026-10-31`) and custom `--start-date`/`--end-date` date windows within `2023-12-01..2028-12-31`: strict `is_custom_window` gating in `scripts/verify_snapshot.py` restricts optional sparse-column relaxation (`_allow_sparse_optional_columns`) and trailing unpublished Bay Wheels S3 month skipping (strictly `== current_month` ONLY, with no day 1–10 prev-month grace; a single-month current-month-only window still fails rather than succeeding with 0 rides) strictly to custom windows (never pinned presets).

The dev snapshot spans July 1–September 30, 2026. BART covers all 92 days. Both SFO monthly feeds end in August. The verifier records these gaps and never inserts estimated observations. Finance includes the most recently closed fiscal year (2026) and available FY 2027 records. See [the receipt checks](./scripts/verify_snapshot.py) for the distinction between upstream changes and local corruption.

## Authoritative Public Data Sources (46 Tables)

- **DataSF Open Data Portal, original sources (18 datasets, PDDL-1.0 Public Domain):** `https://data.sf.gov/resource/<id>.json`
  - The manifest and fetcher use the canonical `data.sf.gov` endpoints. An original local snapshot may predate the portal migration. A new download can contain corrections to historical records. Verify the local receipt before comparing with committed hashes.
  - Conformed geospatial & transit dimensions: `3psu-pn9h` (Streets Active & Retired), `ybh5-27n2` (Traffic Signals), `3mea-di5p` (Enterprise Addressing System, uncapped 224,310 rows), `ajp5-b2md` (Analysis Neighborhoods, 41 rows), `26cr-cadq` (Supervisor Districts, 11 rows; personal `supname` omitted at ingest), `qgnn-b9vv` (Police Districts, 10 rows), `ygmz-vaxd` (Bikeway Network), `i28k-bkz6` (Muni Stops), `9exe-acju` (Muni Simple Routes), `8vzz-qzz9` (Parking Meters), `g8m3-pdis` (Registered Business Locations SCD2, paginated uncapped; personal `ownership_name`, `mailing_address_1`, and `dba_name` stripped at ingest; opaque SHA-256 `business_location_id` surrogate with `certificate_number` and `business_account_id` PII-nullified in `configs/security*.yml`).
  - Civic & mobility facts: `ubvf-ztfx` (Vision Zero Injury Crashes), `wg3w-h783` (SFPD Incident Reports), `vw6y-z8j6` (SF 311 Cases, including a 365-day pre-window open carry-in lookback; excludes cases open >365 days prior to window start), `nuek-vuh3` (Fire/EMS Calls), `imvp-dq3v` (Parking Meter Revenue Transactions), `i98e-djp9` (Building Permits; personal contact fields omitted at ingest), `5cei-gny5` (Rent Board Eviction Notices).
- **DataSF Open Data Portal, source packs (21 datasets):** `https://data.sf.gov/resource/<id>.json`. PDDL-1.0 unless noted.
  - Finance: `xdgd-c79v` (Budget), `bpnb-jwfb` (Spending and Revenue), `n9pm-xkyq` (Vendor Payments, added up on the server by account and month of last voucher activity; vendor names, vouchers and contract titles are never downloaded; about half of the groups cover a single vendor, so an amount can be one unnamed vendor's payment, as it is in the public source), `88g8-5mnd` (Employee Compensation, added up on the server; groups under 5 people are pooled; employee identifiers are never downloaded).
  - Property: `acdm-wktn` (parcel centroids and map lots), `wv5m-vpq2` (Secured Property Tax Rolls), `6jgi-cpb4` (Development Pipeline, CC0-1.0), `aaxw-2cb8` (Affordable Housing Pipeline), `xdht-4php` (Housing Production, US Government Works). Addresses, sponsors, owners, planners and contacts are never downloaded.
  - Enforcement: `vckc-dh2h` (Building Inspections), `gm2e-bten` (DBI Complaints), `nbtm-fbw5` (Notices of Violation), `ab4h-6ztd` (Parking Citations), `d5uh-bk84` (Speed Camera Citations), `tvy3-wexg` (Health Inspections). Licence plates, inspector and business names, street addresses and free text are never downloaded.
  - Airport and trees: `rkru-6vcg` (SFO Passengers), `fpux-q53t` (SFO Landings), `tkzw-k3nq` (Street Trees).
  - Elections and permits: `d6x4-hefw` (Election Precincts; the dataset page states no license, so DataSF's default PDDL-1.0 terms apply), `88s2-6ua9` (Ballot Propositions), `b6tj-gt35` (Street-Use Permits; contacts, agents and addresses are never downloaded).
- **NOAA National Centers for Environmental Information (1 dataset, US Government Works, public domain):** `https://www.ncei.noaa.gov/access/services/data/v1`, station `USW00023234` (**SFO Airport**, about 18 km south of downtown, so it does not show fog or rain differences within the city).
  - `temp_max_c`, `temp_min_c`, `precipitation_mm` and `wind_speed_max_kmh` come from `dataset=daily-summaries` (GHCN-Daily `TMAX`, `TMIN`, `PRCP`, `WSF2`). `WSF2` is the fastest 2-minute wind speed in m/s, stored as km/h (x 3.6).
  - `cloud_cover_mean_pct` is derived from `dataset=local-climatological-data-v2`, `HourlySkyConditions`, routine hourly METAR reports (`FM-15`) only. Each layer reads `CODE:oktas height`; an hour's cover is its largest layer (`CLR`/`SKC` 0, `FEW` 2, `SCT` 4, `BKN` 7, `OVC`/`VV` 8 eighths; a partly obscured sky, `X`, has no amount and is skipped) and a day is the mean over the hours that have a reading, divided by 8. A day with no reading is `NULL`: 2024-11-23, 2025-10-18 and 2026-01-16 in the pinned windows. Fewer than 18 hours have a reading on 32 of 731 `full` days and 19 of 304 `recent` days. The 2024-11-30 result uses one hour.
  - A day runs midnight to midnight **local standard time** (PST) all year, so during daylight saving time it starts and ends one hour later than the local dates used by the fact tables.
  - NOAA publishes with a delay. Early on 2026-12-28 daily values ran through 2026-12-16 (12 days) and sky conditions through 2026-12-07 (21 days); later that day daily values ran through 2026-12-22. Custom windows accept missing trailing days only within 14 days of today; missing leading or interior days fail, and so does a day without precipitation. Cloud cover may be missing for the latest 23 days, and otherwise on 3 days plus 2% of the window (the longest gap since 2024 is 2 days).
  - Many values from 2025-01-26 on come from NOAA's CF6 climate summaries (source flag `1`), which NOAA can replace later. A new download can then differ from the pinned SHA-256.
  - A measurement NOAA does not report stays `NULL`; nothing is filled in.
- **No raw data is committed to git.** Every user downloads each dataset from its publisher under that publisher's license.
- **BART (3 tables from 2 sources).** Attribution: San Francisco Bay Area Rapid Transit District (BART), `https://www.bart.gov`. This project is not affiliated with, sponsored by or endorsed by BART.
  - `raw_bart_od_hourly` and `raw_bart_station_hourly` come from the hourly ridership files at `https://ridership.bart.gov/data/hourly-od/`. [BART's ridership terms](https://www.bart.gov/about/reports/ridership) specify Creative Commons Attribution (CC BY) without a version. We select station pairs and separately aggregate regional trips by station and hour.
  - `raw_bart_stations` comes from the GTFS feed at `https://www.bart.gov/dev/schedules/google_transit.zip` under the [BART Developer License Agreement](https://www.bart.gov/schedules/developers/developer-license-agreement), which is limited and revocable and is **not** an open license. BART trademarks and copyrighted materials may not be used with the data.
- **U.S. Geological Survey (1 table, public domain):** `raw_earthquakes`, `https://earthquake.usgs.gov/fdsnws/event/1/query`. Credit: U.S. Geological Survey. Recent events may still be revised.
- **Bay Wheels System Data (1 dataset, Lyft Bike Data License Agreement):** `https://s3.amazonaws.com/baywheels-data` (downloaded on demand at runtime into gitignored `data/raw/` only — **never** committed or redistributed as a standalone dataset; attribution to Lyft / Bay Wheels required; no implied affiliation, sponsorship, or endorsement; `httpx.Timeout` `30s` connect / `30s` read for S3 XML listing and `30s` connect / `120s` read for ZIP download; filtered strictly to each archive's `YYYY-MM` calendar month, deterministically deduplicated on `ride_id` keeping latest `(started_at, ended_at)`, capped per month at `15,000/mo` for `dev` [`45,000` rows across 3 archives] and `100,000/mo` for `full` [`2,400,000` rows across 24 archives], with `archive_keys`, `archive_sha256s`, `capped`, and `deduped_rows` recorded and validated in both `_fetch_receipt.json` and `snapshots/manifest*.json`; on custom date windows ONLY, an unpublished trailing `== current_month` archive may be skipped with no day 1–10 prev-month grace, while interior/closed months and single-month current-month-only windows fail closed).

## Election results and geographic coverage

The [California Secretary of State](https://www.sos.ca.gov/elections/prior-elections/statewide-election-results) publishes Statements of Vote (SOV) and, for some elections, district supplements (SSOV). The [manifest](./sources_manifest.yml) lists 29 workbooks used by `raw_ca_election_results`. The state summary pages have no SF breakdown. The loader reads county results, checks each proposition’s yes and no counts across all 58 counties against the state totals, and retains only San Francisco. Where supplements exist, it also reconciles each district breakdown to the SF county result.

All presets keep this reference history so short windows can use the same district keys. Time Machine uses the signed certificate for each publication. Election day remains the aggregation date. The [local DataSF archive](https://data.sf.gov/resource/88s2-6ua9.json) has no individual certification dates. Its rows become visible on their DataSF update dates (March 25, 2024 for this edition).

| Election | Statement signed | Supplement signed |
|---|---|---|
| 2024-03-05 | [2024-04-12](https://elections.cdn.sos.ca.gov/sov/2024-primary/sov/25-sov-certificate.pdf) | [2024-06-07](https://elections.cdn.sos.ca.gov/sov/2024-primary/ssov/certificate.pdf) |
| 2024-11-05 | [2024-12-13](https://elections.cdn.sos.ca.gov/sov/2024-general/sov/15-sov-certificate.pdf) | [2025-04-04](https://elections.cdn.sos.ca.gov/sov/2024-general/ssov/certificate.pdf) |
| 2025-11-04 | [2025-12-12](https://elections.cdn.sos.ca.gov/sov/2025-special/sov/09-sov-certificate.pdf) | [2025-12-23](https://elections.cdn.sos.ca.gov/sov/2025-special/ssov/certificate.pdf) |
| 2026-06-02 | [2026-07-10](https://elections.cdn.sos.ca.gov/sov/2026-primary/sov/18-sov-certificate.pdf) | [2026-10-31](https://elections.cdn.sos.ca.gov/sov/2026-primary/ssov/certificate.pdf) |
| 2026-11-03 | [2026-12-11](https://elections.cdn.sos.ca.gov/statewide-elections/2026-general/sov/19-sov-certificate.pdf) | Not published |

| State election | San Francisco coverage in the published files |
|---|---|
| [March 5, 2024 primary](https://www.sos.ca.gov/elections/prior-elections/statewide-election-results/pres-prim-march-2024/statement-vote) | Proposition 1 and both US Senate races at county and district levels. Presidential primary totals by party, including congressional subtotals for two parties. |
| [November 5, 2024 general](https://www.sos.ca.gov/elections/prior-elections/statewide-election-results/general-election-nov-5-2024/statement-vote) | Propositions 2–6 and 32–36, president and both US Senate races at county and district levels. |
| [November 4, 2025 special](https://www.sos.ca.gov/elections/prior-elections/statewide-election-results/statewide-special-nov-4-2025/statement-vote) | Proposition 50 at county and district levels. |
| [June 2, 2026 primary](https://www.sos.ca.gov/elections/prior-elections/statewide-election-results/primary-election-june-2-2026/statement-vote) | Governor at county and district levels, other statewide offices by county. No statewide proposition. |
| [November 3, 2026 general](https://www.sos.ca.gov/elections/prior-elections/statewide-election-results/general-election-november-3-2026/statement-vote) | Propositions 1–5 and 37–45 and statewide offices by county. No district supplement listed on December 28, 2026. |

The statements also cover the SF portion of applicable US House, Assembly, State Senate and Board of Equalization races. District supplements break statewide contests down by SF supervisor districts 1–11, Assembly, Congressional, State Senate and Board of Equalization districts. Keep county-only write-ins at county level. Counts are public factual results. See [California’s conditions of use](https://www.ca.gov/legal/conditions-of-use/) for state-created information and third-party exceptions. We store choice positions and counts, excluding candidate names and workbook copies from the repository.

DataSF [`88s2-6ua9`](https://data.sf.gov/resource/88s2-6ua9.json) supplies 1,998 **local** propositions from 1907 through March 2024. Later SF-only letter propositions and city precinct counts are outside the automated download. The city election sites `sfelections.org` and `sfelections.gov` block automated requests with HTTP 403. No fetcher contacts them. A [local file adapter](./LOCAL_SOV.md) supports separately obtained official statements. Check their terms before use.

The 514 [2022 precinct polygons](https://data.sf.gov/resource/d6x4-hefw.json) connect blocks and parcels to political districts. The [2026 congressional map](https://www.sos.ca.gov/elections/california-redistricting) has different boundaries. The model keeps its keys separate. District results never become precinct vote counts.

## Locked Tooling Versions & License Inventory (`uv.lock`)

Core warehouse, compiler, and verification packages are permissively licensed (**Apache-2.0**, **MIT**, and **BSD**). The isolated Python verification environment in `examples/sf_civic` additionally pulls **6 non-permissive local test/driver dev dependencies** (3 LGPL PostgreSQL drivers, 2 MPL-2.0 utilities, and 1 Artistic-1.0 / GPL-1.0+ transitive dbt helper). **Scope note:** These 6 packages are **local test/driver dev dependencies only** inside `examples/sf_civic/.venv` and are never linked into, imported by, or distributed with the `ehat-server` runtime binary/service.

- **Permissive core stack (Apache-2.0 / MIT / BSD):**
  - `dbt-core==1.10.23` (Apache-2.0)
  - `dbt-clickhouse==1.10.4` (Apache-2.0)
  - `dbt-duckdb==1.12.0` (Apache-2.0)
  - `dbt-postgres==1.10.2` (Apache-2.0)
  - `duckdb`, `pyarrow`, `clickhouse-connect`, `httpx`, `pyyaml` (MIT / Apache-2.0 / BSD)
- **Non-permissive local test/driver dev dependencies (`6` packages in `examples/sf_civic/uv.lock` — local test harness only):**

| Package | Locked Version | License | Role (Local Test/Dev Only) |
| --- | --- | --- | --- |
| `psycopg` | `3.3.11` | `LGPL-3.0-only` | PostgreSQL 17 driver for local conformance testing |
| `psycopg-binary` | `3.3.11` | `LGPL-3.0-only` | Native binary companion for `psycopg` |
| `psycopg2-binary` | `2.9.13` | `LGPL with exceptions` | Transitive Postgres driver via `dbt-postgres` |
| `certifi` | `2026.11.20` | `MPL-2.0` | TLS CA bundle (transitive via `httpx` / `requests`) |
| `pathspec` | `0.12.1` | `MPL-2.0` | Gitignore path matching (transitive via `dbt-core`) |
| `text-unidecode` | `1.3` | `Artistic-1.0 / GPL-1.0+` | ASCII transliteration (transitive via `python-slugify` / `dbt-core`) |

## First-Run Hydration & Offline Verification

```bash
cd examples/sf_civic
# 1. First-run hydration directly from public internet URLs (populates gitignored data/raw/<preset>/)
uv run python scripts/fetch_raw.py --preset dev
uv run python scripts/verify_snapshot.py --preset dev --mode internet

# Optional: hydrate the 2-year full (10,706,956-row), 2026 recent (1,909,311-row), or custom date-window datasets
uv run python scripts/fetch_raw.py --preset full
uv run python scripts/verify_snapshot.py --preset full --mode internet
uv run python scripts/fetch_raw.py --preset recent
uv run python scripts/verify_snapshot.py --preset recent --mode internet
uv run python scripts/source_coverage.py --preset recent

# 2. Subsequent offline verification (zero network calls)
#    `--offline` verifies local Parquets against data/raw/<preset>/_fetch_receipt.json AND all
#    committed manifest provenance, schema, row-bound, date/per-month/gap/sampling/carry-in,
#    PK uniqueness, Bay Wheels archive provenance, and zero-PII invariants
#    (succeeds on fresh clones even when DataSF updates live dimensions upstream).
uv run python scripts/build.py --offline

# 3. Strict byte-identical SHA-256 verification against committed snapshots/manifest*.json
#    (supports both full runs and light suites via `--tables`) and dev containment in full_through_2026
uv run python scripts/verify_snapshot.py --preset dev --mode strict-sha256
uv run python scripts/verify_snapshot.py --preset full --mode strict-sha256
uv run python scripts/verify_snapshot.py --preset recent --mode strict-sha256
# Fetch both dev and full_through_2026 from the same source revisions
uv run python scripts/verify_snapshot.py --check-dev-in-full
```

See also the full schema dictionary ([`DATA_DICTIONARY.md`](./DATA_DICTIONARY.md)).
