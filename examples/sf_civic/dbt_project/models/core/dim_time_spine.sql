{{ config(materialized='table') }}

with spine as (
    {{ date_spine_days(var('sf_civic_spine_start', '2023-12-01'), var('sf_civic_spine_end', '2028-12-31')) }}
)

select
    date_day,
    {{ trunc_week('date_day') }} as date_week,
    {{ trunc_month('date_day') }} as date_month,
    cast(extract(year from date_day) as bigint) as calendar_year,
    cast(extract(month from date_day) as bigint) as calendar_month,
    cast(extract(day from date_day) as bigint) as day_of_month,
    -- San Francisco's fiscal year starts July 1 and is named for the calendar year it ends in.
    cast(extract(year from date_day) as bigint) + case when extract(month from date_day) >= 7 then 1 else 0 end as fiscal_year,
    cast(case
        when extract(month from date_day) in (7, 8, 9) then 1
        when extract(month from date_day) in (10, 11, 12) then 2
        when extract(month from date_day) in (1, 2, 3) then 3
        else 4
    end as bigint) as fiscal_quarter,
    cast(extract(month from date_day) as bigint) + case when extract(month from date_day) >= 7 then -6 else 6 end as fiscal_month_num,
    {{ to_dt(
        to_str("cast(extract(year from date_day) as bigint) - case when extract(month from date_day) >= 7 then 0 else 1 end") ~ " || '-07-01'"
    ) }} as fiscal_year_start_date,
    -- July starts fiscal Q1. The boundary dates coincide with calendar quarters.
    {{ to_dt("date_trunc('quarter', date_day)") }} as fiscal_quarter_start_date
from spine
