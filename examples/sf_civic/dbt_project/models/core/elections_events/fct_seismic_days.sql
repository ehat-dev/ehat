{{ config(materialized='incremental', unique_key='date_day') }}

-- Only a complete local day can be quiet. The event fact retains today's observations too.
with days as (
    select date_day
    from {{ ref('dim_time_spine') }}
    where date_day >= {{ to_dt("'" ~ var('sf_civic_window_start') ~ "'") }}
      and date_day <= {{ sf_civic_backlog_window_end() }}
      and date_day <= {{ to_dt("'" ~ var('sf_civic_seismic_complete_through', var('sf_civic_window_end')) ~ "'") }}
),
events as (
    select
        event_date,
        sum(is_earthquake) as earthquake_count,
        sum(1 - is_earthquake) as other_event_count,
        sum(is_significant_earthquake) as significant_earthquake_count,
        max(earthquake_magnitude) as max_earthquake_magnitude
    from {{ ref('fct_earthquakes') }}
    group by event_date
)

select
    d.date_day as date_day,
    coalesce(e.earthquake_count, 0) as earthquake_count,
    coalesce(e.other_event_count, 0) as other_event_count,
    coalesce(e.significant_earthquake_count, 0) as significant_earthquake_count,
    e.max_earthquake_magnitude as max_earthquake_magnitude,
    {{ bool_flag('coalesce(e.earthquake_count, 0) = 0') }} as is_quiet_day
from days d
left join events e
    on d.date_day = e.event_date
