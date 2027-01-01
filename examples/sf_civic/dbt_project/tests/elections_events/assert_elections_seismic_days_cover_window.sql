-- Bound the loader window by the date of the USGS download and the replay clock.
with bounds as (
    select
        {{ to_dt('window_start') }} as first_day,
        least(case
            when {{ to_dt('as_of_date') }} < {{ to_dt('window_end') }} then {{ to_dt('as_of_date') }}
            else {{ to_dt('window_end') }}
        end, {{ to_dt("'" ~ var('sf_civic_seismic_complete_through', var('sf_civic_window_end')) ~ "'") }}) as last_day
    from sf_civic_raw._sf_civic_preset_meta
),
actual as (
    select
        min(date_day) as first_day,
        max(date_day) as last_day,
        count(*) as day_count,
        coalesce(sum(earthquake_count + other_event_count), 0) as events_on_days
    from {{ ref('fct_seismic_days') }}
)
select a.first_day as actual_first_day, a.last_day as actual_last_day, a.day_count, a.events_on_days
from bounds b
cross join actual a
where (b.last_day < b.first_day and a.day_count <> 0)
   or (b.last_day >= b.first_day and (
       a.day_count <> {{ days_between('b.first_day', 'b.last_day') }} + 1
       or a.first_day <> b.first_day
       or a.last_day <> b.last_day
   ))
   or a.events_on_days <> (select count(*) from {{ ref('fct_earthquakes') }}
                           where event_date <= (select last_day from bounds))
