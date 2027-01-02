-- Verifies that ambiguous America/Los_Angeles fall-back DST timestamps resolve identically to
-- PST (fold=1, UTC-8) across ClickHouse, DuckDB, and Postgres 17 via the to_ts() macro,
-- alongside standard winter PST and summer PDT anchors.
with probes as (
    select
        'dst_fallback_2024_11_03' as probe_name,
        {{ to_ts("'2024-11-03T01:30:00.000'") }} as parsed_utc,
        '2024-11-03 09:30:00' as expected_utc
    union all
    select
        'dst_fallback_2025_11_02' as probe_name,
        {{ to_ts("'2025-11-02T01:30:00.000'") }} as parsed_utc,
        '2025-11-02 09:30:00' as expected_utc
    union all
    select
        'pst_winter_2025_01_15' as probe_name,
        {{ to_ts("'2025-01-15T12:00:00.000'") }} as parsed_utc,
        '2025-01-15 20:00:00' as expected_utc
    union all
    select
        'pdt_summer_2025_07_04' as probe_name,
        {{ to_ts("'2025-07-04T12:00:00.000'") }} as parsed_utc,
        '2025-07-04 19:00:00' as expected_utc
),
formatted as (
    select
        probe_name,
        expected_utc,
        {%- if target.type == 'clickhouse' %}
        if(isNull(parsed_utc), '__NULL__', formatDateTime(parsed_utc, '%Y-%m-%d %H:%i:%S', 'UTC')) as observed_utc
        {%- elif target.type == 'postgres' %}
        coalesce(to_char(parsed_utc AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'), '__NULL__') as observed_utc
        {%- else %}
        coalesce(strftime(parsed_utc AT TIME ZONE 'UTC', '%Y-%m-%d %H:%M:%S'), '__NULL__') as observed_utc
        {%- endif %}
    from probes
)
select
    probe_name,
    observed_utc,
    expected_utc
from formatted
where observed_utc != expected_utc
