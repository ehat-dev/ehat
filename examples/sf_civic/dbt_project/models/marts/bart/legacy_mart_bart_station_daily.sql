{{ config(materialized='table', schema='sf_civic_marts') }}

-- The wide daily station table an analyst team would have built: ridership, peaks and station attributes per day.
select
    f.exit_date as exit_date,
    f.station_code as station_code,
    s.station_name as station_name,
    s.county as county,
    s.flow_area as flow_area,
    f.tenant_id as tenant_id,
    sum(f.entries) as entries,
    sum(f.exits) as exits,
    sum(f.net_exits) as net_exits,
    sum(case when f.time_period = 'am_peak' then f.exits else 0 end) as am_peak_exits,
    sum(case when f.time_period = 'pm_peak' then f.entries else 0 end) as pm_peak_entries,
    sum(case when f.day_type <> 'weekday' then f.exits else 0 end) as weekend_exits,
    count(*) as active_hours
from {{ ref('fct_bart_station_hourly') }} f
left join {{ ref('dim_bart_stations') }} s
    on f.station_code = s.station_code
group by 1, 2, 3, 4, 5, 6
