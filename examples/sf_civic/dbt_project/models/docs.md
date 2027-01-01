{% docs sf_civic_overview %}
The SF Civic warehouse builds 46 public-data tables from DataSF, NOAA, Bay Wheels, BART,
California Secretary of State and USGS. See the example's `PROVENANCE.md` for source URLs, usage terms
and limits on coverage. The six domain packs are part of the default build.

dbt stages and enriches the raw tables, builds dimensions and facts, and publishes marts.
MetricFlow 0.214.0 exposes the measures on DuckDB, ClickHouse and PostgreSQL. The conformance
suite compares query results across engines and checks completeness and tenant access.
{% enddocs %}

{% docs block_cnn %}
San Francisco Centerline Network Number (CNN) uniquely identifying a street block segment between
two consecutive intersections. Validated foreign key to `dim_street_blocks.block_cnn`. Facts without
a native CNN are snapped via EAS normalized address (`dim_addresses`) and/or a 3x3 geo-grid
nearest-block search (`nearest_block_by_geo` macro in `macros/compat.sql`, ~220m cell width with
`cos^2(37.77 deg) ~= 0.624` longitude scaling).
{% enddocs %}

{% docs intersection_cnn %}
San Francisco Centerline Network Number (CNN) uniquely identifying a street intersection node where
two or more street blocks meet (`from_intersection_cnn` / `to_intersection_cnn` on
`dim_street_blocks`). Validated foreign key to `dim_intersections.intersection_cnn`.
{% enddocs %}

{% docs neighborhood_id %}
Deterministic 12-hex surrogate primary/foreign key (`nh_<12-hex>`) derived from the lowercased,
trimmed canonical San Francisco Analysis Neighborhood name via `neighborhood_surrogate_id()` in
`macros/compat.sql`. Validated foreign key to `dim_neighborhoods.neighborhood_id` (NULL when
neighborhood is unknown/unmapped).
{% enddocs %}

{% docs neighborhood_name %}
Canonical San Francisco Analysis Neighborhood display name (one of the 41 official boundaries in
`dim_neighborhoods.neighborhood_name`). Normalized via `norm_neighborhood()` in `macros/compat.sql`
(maps `Financial District/South Beach` -> `Financial District`, `Bayview District`/`Bayview Heights`/
`Hunters Point` -> `Bayview Hunters Point`, `Crocker Amazon` -> `Excelsior`, and nulls out
`None`/`N/A`/`San Francisco Bay`/`North Waterfront`).
{% enddocs %}

{% docs supervisor_district_num %}
San Francisco Board of Supervisors district number (`1` through `11`; `0` nulled out). Foreign key
to `dim_supervisor_districts.supervisor_district_num`. Drives regional multi-tenant RLS assignment
via `dim_supervisor_districts.tenant_id`.
{% enddocs %}

{% docs precinct_id %}
Deterministic 12-hex surrogate primary/foreign key (`prec_<12-hex>`) derived from the lowercased,
trimmed canonical SFPD Police District name via `precinct_surrogate_id()` in `macros/compat.sql`.
Validated foreign key to `dim_police_precincts.precinct_id` (NULL when precinct is unknown/unmapped).
{% enddocs %}

{% docs precinct_name %}
Canonical SFPD Police District (precinct) display name in uppercase (one of the 10 precincts in
`dim_police_precincts.precinct_name`: `BAYVIEW`, `CENTRAL`, `INGLESIDE`, `MISSION`, `NORTHERN`,
`PARK`, `RICHMOND`, `SOUTHERN`, `TARAVAL`, `TENDERLOIN`). Normalized via `norm_precinct()` in
`macros/compat.sql` (nulls out `OUT OF SF`, `UNASSIGNED`, `NONE`, `N/A`); falls back to
`dim_neighborhoods.primary_precinct_id` (from static seed `sf_neighborhood_precincts`).
{% enddocs %}

{% docs geo_id %}
Deterministic, always non-null 16-hex surrogate geographic hierarchy key (`geo_<16-hex>`) computed
over `(block_cnn, neighborhood_id, precinct_id, supervisor_district_num)` via `geo_surrogate_id()`
in `macros/compat.sql`. Validated foreign key to `dim_geo_hierarchy.geo_id`, unifying block-,
neighborhood-, precinct-, supervisor-district-, and citywide-unknown-grain rows under one conformed
geographic entity across ClickHouse, PostgreSQL, and DuckDB.
{% enddocs %}

{% docs geo_grain %}
Finest non-null geographic resolution encoded by a `dim_geo_hierarchy` row, computed via
`geo_grain_label()`: `'block'` (has `block_cnn`), `'neighborhood'` (no block, has `neighborhood_id`),
`'precinct'` (no block/neighborhood, has `precinct_id`), `'supervisor_district'` (only district), or
`'citywide_unknown'` (all four geographic keys NULL).
{% enddocs %}

{% docs tenant_id %}
Region that owns the row, which access rules can filter on. Foreign key to `dim_tenants.tenant_id` with 4 values:
- `tenant_sf_north_west`: Supervisor Districts 1, 2, 3, 4
- `tenant_sf_central`: Supervisor Districts 5, 6, 8, 9
- `tenant_sf_south`: Supervisor Districts 7, 10, 11
- `tenant_sf_citywide`: Unmapped / citywide fallback

Computed with single-source-of-truth precedence: `dim_supervisor_districts.tenant_id` ->
`dim_neighborhoods.primary_tenant_id` -> snapped block/intersection `tenant_id` -> `tenant_sf_citywide`.
{% enddocs %}

{% docs weather_date %}
San Francisco local calendar date (`America/Los_Angeles`) left-joined to
`dim_weather_daily.weather_date` (and MetricFlow entity `weather_day`). NOAA weather days are PST all year, so
during daylight saving time they start and end one hour later than the local date. Matches the fact's primary
event date (`collision_date`, `incident_date`, `opened_date`, `snapshot_date`, `call_date`,
`session_date`, `filed_date`, `file_date`, `trip_date`) for every date within weather coverage, and
stays cleanly `NULL` under the trailing NOAA publisher lag or weather-less light suites.
{% enddocs %}

{% docs utc_timestamp %}
UTC-normalized timestamp parsed from timezone-naive San Francisco local (`America/Los_Angeles`)
strings via `to_ts()` in `macros/compat.sql`. Normalizing to UTC guarantees accurate elapsed-time
differences (`diff_seconds`) across Daylight Saving Time transitions (for example, spring-forward
on 2025-03-09).
{% enddocs %}

{% docs pii_nullify %}
Personal data: an address, coordinate or incident number that should be hidden from readers without access.
{% enddocs %}
