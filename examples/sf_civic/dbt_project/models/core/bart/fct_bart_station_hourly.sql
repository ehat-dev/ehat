{{ config(materialized='incremental', unique_key='station_hour_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

select
    t.station_hour_id as station_hour_id,
    t.exit_date as exit_date,
    t.exit_hour as exit_hour,
    {{ bart_hour_ts('t.exit_date', 't.exit_hour') }} as exit_hour_ts,
    t.service_date as service_date,
    {{ bart_day_type('t.service_date') }} as day_type,
    {{ bart_time_period('t.service_date', 't.exit_hour') }} as time_period,
    t.station_code as station_code,
    s.geo_id as geo_id,
    s.tenant_id as tenant_id,
    t.entries as entries,
    t.exits as exits,
    t.exits - t.entries as net_exits
from {{ ref('stg_bart_station_hourly') }} t
left join {{ ref('int_bart_stations') }} s
    on t.station_code = s.station_code
