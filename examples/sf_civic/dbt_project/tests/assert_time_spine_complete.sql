-- Verifies calendar completeness of BOTH dim_time_spine (daily: exact 1,858 days for default
-- 2023-12-01..2028-12-31, non-null derivations, Monday week starts) AND dim_time_spine_hourly
-- (hourly: exact 24 * expected_days = 44,592 distinct UTC hours, 0 NULLs, 0 gaps, exact bidirectional
-- equality against independently generated UTC hourly sequence, hour-aligned timestamps with
-- minute=0 & second=0, and exact agreement with stored date_day & hour_of_day).
{% set spine_start = var('sf_civic_spine_start', '2023-12-01') %}
{% set spine_end = var('sf_civic_spine_end', '2028-12-31') %}
with expected_days as (
    {{ date_spine_days(spine_start, spine_end) }}
),
expected_hours as (
{% if target.type == 'clickhouse' %}
    select
        addHours(toDateTime64('{{ spine_start }} 00:00:00', 3, 'UTC'), toInt64(number)) as expected_date_hour,
        toDate32(toTimeZone(addHours(toDateTime64('{{ spine_start }} 00:00:00', 3, 'UTC'), toInt64(number)), 'UTC')) as expected_date_day,
        toInt64(toHour(toTimeZone(addHours(toDateTime64('{{ spine_start }} 00:00:00', 3, 'UTC'), toInt64(number)), 'UTC'))) as expected_hour_of_day,
        toInt64(1) as exp_marker
    from numbers(
        toUInt64(
            (dateDiff('day', toDate32('{{ spine_start }}'), toDate32('{{ spine_end }}')) + 1) * 24
        )
    )
{% elif target.type == 'postgres' %}
    select
        cast(gs as timestamptz) as expected_date_hour,
        cast(cast(gs as timestamptz) at time zone 'UTC' as date) as expected_date_day,
        cast(extract(hour from (cast(gs as timestamptz) at time zone 'UTC')) as bigint) as expected_hour_of_day,
        cast(1 as bigint) as exp_marker
    from generate_series(
        timestamptz '{{ spine_start }} 00:00:00+00',
        timestamptz '{{ spine_end }} 23:00:00+00',
        interval '1 hour'
    ) as gs
{% else %}
    select
        cast(gs as timestamptz) as expected_date_hour,
        cast(timezone('UTC', cast(gs as timestamptz)) as date) as expected_date_day,
        cast(extract(hour from timezone('UTC', cast(gs as timestamptz))) as bigint) as expected_hour_of_day,
        cast(1 as bigint) as exp_marker
    from generate_series(
        timestamptz '{{ spine_start }} 00:00:00+00',
        timestamptz '{{ spine_end }} 23:00:00+00',
        interval '1 hour'
    ) as t(gs)
{% endif %}
),
exp_stats as (
    select
        min(date_day) as exp_min,
        max(date_day) as exp_max,
        cast(count(*) as bigint) as exp_cnt
    from expected_days
),
obs_stats as (
    select
        min(date_day) as obs_min,
        max(date_day) as obs_max,
        cast(count(*) as bigint) as obs_cnt,
        cast(count(distinct date_day) as bigint) as obs_distinct_cnt
    from {{ ref('dim_time_spine') }}
),
bad_bounds as (
    select
        'time_spine_bounds_or_count_mismatch' as violation,
        coalesce(cast(o.obs_min as varchar), '__NULL__') as detail_a,
        coalesce(cast(o.obs_max as varchar), '__NULL__') as detail_b,
        cast(o.obs_cnt as bigint) as obs_val,
        cast(e.exp_cnt as bigint) as exp_val
    from obs_stats o
    cross join exp_stats e
    where o.obs_min is null
       or o.obs_max is null
       or o.obs_min != e.exp_min
       or o.obs_max != e.exp_max
       or o.obs_cnt != e.exp_cnt
       or o.obs_distinct_cnt != e.exp_cnt
       or (e.exp_min = {{ to_dt("'2023-12-01'") }} and e.exp_max = {{ to_dt("'2028-12-31'") }} and o.obs_cnt != 1858)
),
bad_derivations as (
    select
        'time_spine_null_or_derived_mismatch' as violation,
        coalesce(cast(date_day as varchar), '__NULL__') as detail_a,
        coalesce(cast(date_week as varchar), '__NULL__') as detail_b,
        cast(coalesce(calendar_month, -1) as bigint) as obs_val,
        cast(coalesce(day_of_month, -1) as bigint) as exp_val
    from {{ ref('dim_time_spine') }}
    where date_day is null
       or date_week is null
       or date_month is null
       or calendar_year is null
       or calendar_month is null
       or day_of_month is null
       or date_week != {{ trunc_week('date_day') }}
       or date_month != {{ trunc_month('date_day') }}
       or cast(calendar_year as bigint) != cast(extract(year from date_day) as bigint)
       or cast(calendar_month as bigint) != cast(extract(month from date_day) as bigint)
       or cast(day_of_month as bigint) != cast(extract(day from date_day) as bigint)
       or date_week > date_day
       or {{ add_days('date_week', 6) }} < date_day
       or (date_day = {{ to_dt("'2025-01-05'") }} and date_week != {{ to_dt("'2024-12-30'") }})
       or (date_day = {{ to_dt("'2025-01-06'") }} and date_week != {{ to_dt("'2025-01-06'") }})
),
expected_fiscal as (
    {%- for day, fy, fq, fm, fy_start in [
        ('2024-02-29', 2024, 3, 8, '2023-07-01'),
        ('2024-06-30', 2024, 4, 12, '2023-07-01'),
        ('2024-07-01', 2025, 1, 1, '2024-07-01'),
        ('2024-09-30', 2025, 1, 3, '2024-07-01'),
        ('2024-10-01', 2025, 2, 4, '2024-07-01'),
        ('2024-12-31', 2025, 2, 6, '2024-07-01'),
        ('2025-01-01', 2025, 3, 7, '2024-07-01'),
        ('2025-03-31', 2025, 3, 9, '2024-07-01'),
        ('2025-04-01', 2025, 4, 10, '2024-07-01'),
        ('2025-06-30', 2025, 4, 12, '2024-07-01'),
        ('2025-07-01', 2026, 1, 1, '2025-07-01')
    ] %}
    select
        {{ to_dt("'" ~ day ~ "'") }} as fiscal_day,
        {{ fy }} as exp_fiscal_year,
        {{ fq }} as exp_fiscal_quarter,
        {{ fm }} as exp_fiscal_month_num,
        {{ to_dt("'" ~ fy_start ~ "'") }} as exp_fiscal_year_start_date
    {{ 'union all' if not loop.last }}
    {%- endfor %}
),
bad_fiscal_boundaries as (
    select
        'time_spine_fiscal_boundary_mismatch' as violation,
        cast(e.fiscal_day as varchar) as detail_a,
        coalesce(cast(t.fiscal_year_start_date as varchar), '__NULL__') as detail_b,
        cast(coalesce(t.fiscal_year * 10000 + t.fiscal_quarter * 100 + t.fiscal_month_num, -1) as bigint) as obs_val,
        cast(e.exp_fiscal_year * 10000 + e.exp_fiscal_quarter * 100 + e.exp_fiscal_month_num as bigint) as exp_val
    from expected_fiscal e
    left join {{ ref('dim_time_spine') }} t
        on t.date_day = e.fiscal_day
    where e.fiscal_day between {{ to_dt("'" ~ spine_start ~ "'") }} and {{ to_dt("'" ~ spine_end ~ "'") }}
      and (
          t.date_day is null
          or t.fiscal_year != e.exp_fiscal_year
          or t.fiscal_quarter != e.exp_fiscal_quarter
          or t.fiscal_month_num != e.exp_fiscal_month_num
          or t.fiscal_year_start_date != e.exp_fiscal_year_start_date
          or extract(year from t.fiscal_quarter_start_date) != extract(year from e.fiscal_day)
          or extract(month from t.fiscal_quarter_start_date) != case e.exp_fiscal_quarter
              when 1 then 7 when 2 then 10 when 3 then 1 when 4 then 4 end
          or extract(day from t.fiscal_quarter_start_date) != 1
      )
),
bad_fiscal_years as (
    select
        'time_spine_fiscal_year_span_mismatch' as violation,
        coalesce(cast(min(date_day) as varchar), '__NULL__') as detail_a,
        coalesce(cast(max(date_day) as varchar), '__NULL__') as detail_b,
        fiscal_year as obs_val,
        cast(count(distinct fiscal_month_num) as bigint) as exp_val
    from {{ ref('dim_time_spine') }}
    group by fiscal_year
    having min(date_day) < min(fiscal_year_start_date)
        or min(fiscal_year_start_date) != max(fiscal_year_start_date)
        or max(date_day) > {{ add_days('min(fiscal_year_start_date)', 365) }}
),
hourly_obs_stats as (
    select
        min(date_day) as obs_min_day,
        max(date_day) as obs_max_day,
        cast(count(*) as bigint) as obs_cnt,
        cast(count(distinct date_hour) as bigint) as obs_distinct_hours,
        cast(count(distinct date_day) as bigint) as obs_distinct_days
    from {{ ref('dim_time_spine_hourly') }}
),
bad_hourly_bounds as (
    select
        'hourly_time_spine_bounds_or_count_mismatch' as violation,
        coalesce(cast(h.obs_min_day as varchar), '__NULL__') as detail_a,
        coalesce(cast(h.obs_max_day as varchar), '__NULL__') as detail_b,
        h.obs_cnt as obs_val,
        e.exp_cnt * 24 as exp_val
    from hourly_obs_stats h
    cross join exp_stats e
    where h.obs_min_day is null
       or h.obs_max_day is null
       or h.obs_min_day != e.exp_min
       or h.obs_max_day != e.exp_max
       or h.obs_cnt != e.exp_cnt * 24
       or h.obs_distinct_hours != e.exp_cnt * 24
       or h.obs_distinct_days != e.exp_cnt
       or (e.exp_min = {{ to_dt("'2023-12-01'") }} and e.exp_max = {{ to_dt("'2028-12-31'") }} and h.obs_cnt != 44592)
),
bad_hourly_rows as (
    select
        'hourly_time_spine_null_or_hour_range_violation' as violation,
        coalesce(cast(date_day as varchar), '__NULL__') as detail_a,
        coalesce(cast(date_hour as varchar), '__NULL__') as detail_b,
        cast(coalesce(hour_of_day, -1) as bigint) as obs_val,
        cast(24 as bigint) as exp_val
    from {{ ref('dim_time_spine_hourly') }}
    where date_hour is null
       or date_day is null
       or hour_of_day is null
       or hour_of_day < 0
       or hour_of_day > 23
),
hourly_by_day as (
    select
        date_day,
        cast(count(*) as bigint) as hr_cnt,
        cast(count(distinct hour_of_day) as bigint) as hr_distinct_cnt
    from {{ ref('dim_time_spine_hourly') }}
    group by date_day
),
bad_hourly_gaps as (
    select
        'hourly_time_spine_day_gap_or_dup' as violation,
        cast(e.date_day as varchar) as detail_a,
        'expected_24_hours' as detail_b,
        coalesce(h.hr_cnt, 0) as obs_val,
        cast(24 as bigint) as exp_val
    from expected_days e
    left join hourly_by_day h
        on e.date_day = h.date_day
    where h.date_day is null
       or h.hr_cnt != 24
       or h.hr_distinct_cnt != 24
),
bad_hourly_alignment as (
    select
        'hourly_time_spine_timestamp_alignment_or_calendar_mismatch' as violation,
        coalesce(cast(date_day as varchar), '__NULL__') as detail_a,
        coalesce(cast(date_hour as varchar), '__NULL__') as detail_b,
        cast(coalesce(hour_of_day, -1) as bigint) as obs_val,
{% if target.type == 'clickhouse' %}
        toInt64(toHour(toTimeZone(date_hour, 'UTC'))) as exp_val
    from {{ ref('dim_time_spine_hourly') }}
    where date_hour is not null
      and (
          toMinute(toTimeZone(date_hour, 'UTC')) != 0
          or toSecond(toTimeZone(date_hour, 'UTC')) != 0
          or toDateTime64(toStartOfHour(toTimeZone(date_hour, 'UTC')), 3, 'UTC') != toTimeZone(date_hour, 'UTC')
          or toDate32(toTimeZone(date_hour, 'UTC')) != date_day
          or toInt64(toHour(toTimeZone(date_hour, 'UTC'))) != cast(hour_of_day as Int64)
      )
{% elif target.type == 'postgres' %}
        cast(extract(hour from (date_hour at time zone 'UTC')) as bigint) as exp_val
    from {{ ref('dim_time_spine_hourly') }}
    where date_hour is not null
      and (
          cast(extract(minute from (date_hour at time zone 'UTC')) as bigint) != 0
          or extract(second from (date_hour at time zone 'UTC')) != 0
          or date_trunc('hour', date_hour at time zone 'UTC') != (date_hour at time zone 'UTC')
          or cast(date_hour at time zone 'UTC' as date) != date_day
          or cast(extract(hour from (date_hour at time zone 'UTC')) as bigint) != cast(hour_of_day as bigint)
      )
{% else %}
        cast(extract(hour from timezone('UTC', date_hour)) as bigint) as exp_val
    from {{ ref('dim_time_spine_hourly') }}
    where date_hour is not null
      and (
          cast(extract(minute from timezone('UTC', date_hour)) as bigint) != 0
          or extract(second from timezone('UTC', date_hour)) != 0
          or date_trunc('hour', timezone('UTC', date_hour)) != timezone('UTC', date_hour)
          or cast(timezone('UTC', date_hour) as date) != date_day
          or cast(extract(hour from timezone('UTC', date_hour)) as bigint) != cast(hour_of_day as bigint)
      )
{% endif %}
),
hourly_obs_by_ts as (
    select
        date_hour,
        cast(count(*) as bigint) as ts_cnt
    from {{ ref('dim_time_spine_hourly') }}
    where date_hour is not null
    group by date_hour
),
bad_hourly_missing_expected as (
    select
        'hourly_time_spine_missing_expected_hour' as violation,
        cast(e.expected_date_day as varchar) as detail_a,
        cast(e.expected_date_hour as varchar) as detail_b,
        coalesce(o.ts_cnt, 0) as obs_val,
        cast(1 as bigint) as exp_val
    from expected_hours e
    left join hourly_obs_by_ts o
        on e.expected_date_hour = o.date_hour
    where o.ts_cnt is null
       or o.ts_cnt != 1
),
bad_hourly_unexpected_ts as (
    select
        'hourly_time_spine_unexpected_or_relocated_hour' as violation,
        coalesce(cast(o.date_hour as varchar), '__NULL__') as detail_a,
        'not_in_expected_utc_sequence' as detail_b,
        o.ts_cnt as obs_val,
        cast(0 as bigint) as exp_val
    from hourly_obs_by_ts o
    left join expected_hours e
        on o.date_hour = e.expected_date_hour
    where e.exp_marker is null
       or e.exp_marker != 1
       or o.ts_cnt != 1
)
select * from bad_bounds
union all
select * from bad_derivations
union all
select * from bad_fiscal_boundaries
union all
select * from bad_fiscal_years
union all
select * from bad_hourly_bounds
union all
select * from bad_hourly_rows
union all
select * from bad_hourly_gaps
union all
select * from bad_hourly_alignment
union all
select * from bad_hourly_missing_expected
union all
select * from bad_hourly_unexpected_ts
