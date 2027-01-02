{{ config(materialized='table') }}

-- Hourly UTC time spine (default 2023-12-01 00:00:00Z through 2028-12-31 23:00:00Z).
-- Portable across ClickHouse 25.12, Postgres 17, and DuckDB with identical UTC `date_hour`, `date_day`, `hour_of_day`.
{% set spine_start = var('sf_civic_spine_start', '2023-12-01') %}
{% set spine_end = var('sf_civic_spine_end', '2028-12-31') %}
{% if spine_start > spine_end %}
  {{ exceptions.raise_compiler_error("dim_time_spine_hourly: sf_civic_spine_start (" ~ spine_start ~ ") must be <= sf_civic_spine_end (" ~ spine_end ~ ")") }}
{% endif %}

{% if target.type == 'clickhouse' %}
with spine as (
    select
        addHours(toDateTime64('{{ spine_start }} 00:00:00', 3, 'UTC'), toInt64(number)) as date_hour
    from numbers(
        toUInt64(
            (dateDiff('day', toDate32('{{ spine_start }}'), toDate32('{{ spine_end }}')) + 1) * 24
        )
    )
)

select
    date_hour,
    toDate32(toTimeZone(date_hour, 'UTC')) as date_day,
    toInt64(toHour(toTimeZone(date_hour, 'UTC'))) as hour_of_day
from spine
{% elif target.type == 'postgres' %}
with spine as (
    select
        cast(gs as timestamptz) as date_hour
    from generate_series(
        timestamptz '{{ spine_start }} 00:00:00+00',
        timestamptz '{{ spine_end }} 23:00:00+00',
        interval '1 hour'
    ) as gs
)

select
    date_hour,
    cast(date_hour at time zone 'UTC' as date) as date_day,
    cast(extract(hour from (date_hour at time zone 'UTC')) as bigint) as hour_of_day
from spine
{% else %}
with spine as (
    select
        cast(gs as timestamptz) as date_hour
    from generate_series(
        timestamptz '{{ spine_start }} 00:00:00+00',
        timestamptz '{{ spine_end }} 23:00:00+00',
        interval '1 hour'
    ) as t(gs)
)

select
    date_hour,
    cast(timezone('UTC', date_hour) as date) as date_day,
    cast(extract(hour from timezone('UTC', date_hour)) as bigint) as hour_of_day
from spine
{% endif %}
