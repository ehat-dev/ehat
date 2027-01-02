{{ config(materialized='table') }}

-- Legacy Mart #5:
-- Wide crash-grain table joining Vision Zero crashes with intersection signals, street block bike-lane/meter density,
-- Muni stop proximity, neighborhood/precinct hierarchy, and daily SF weather.
with muni_by_block as (
    select
        mg.block_cnn as block_cnn,
        count(*) as muni_stop_count
    from {{ ref('dim_muni_stops') }} s
    inner join {{ ref('dim_geo_hierarchy') }} mg
        on s.geo_id = mg.geo_id
    where mg.block_cnn is not null
    group by mg.block_cnn
)

select
    c.crash_id as crash_id,
    c.case_id as case_id,
    c.collision_ts as collision_ts,
    c.collision_date as collision_date,
    c.tenant_id as tenant_id,
    c.intersection_cnn as intersection_cnn,
    i.intersection_name as intersection_name,
    coalesce(i.has_traffic_signal, 0) as has_traffic_signal,
    coalesce(i.has_ped_signal, 0) as has_ped_signal,
    coalesce(i.has_accessible_ped_signal, 0) as has_accessible_ped_signal,
    g.block_cnn as block_cnn,
    b.street_name as street_name,
    b.street_class_code as street_class_code,
    coalesce(b.has_bike_lane, 0) as has_bike_lane,
    coalesce(b.has_protected_bike_lane, 0) as has_protected_bike_lane,
    coalesce(b.parking_meter_count, 0) as parking_meter_count,
    coalesce(ms.muni_stop_count, 0) as muni_stop_count,
    nh.neighborhood_name as neighborhood_name,
    pr.precinct_name as precinct_name,
    g.supervisor_district_num as supervisor_district_num,
    w.weather_regime as weather_regime,
    w.is_rainy_day as is_rainy_day,
    w.precipitation_mm as precipitation_mm,
    c.collision_severity as collision_severity,
    c.number_injured as number_injured,
    c.number_killed as number_killed,
    c.is_fatal_crash as is_fatal_crash,
    c.involves_pedestrian as involves_pedestrian,
    c.involves_cyclist as involves_cyclist,
    c.collision_type as collision_type,
    c.party1_type as party1_type,
    c.party2_type as party2_type,
    c.lighting_condition as lighting_condition
from {{ ref('fct_traffic_crashes') }} c
left join {{ ref('dim_geo_hierarchy') }} g
    on c.geo_id = g.geo_id
left join {{ ref('dim_neighborhoods') }} nh
    on g.neighborhood_id = nh.neighborhood_id
left join {{ ref('dim_police_precincts') }} pr
    on g.precinct_id = pr.precinct_id
left join {{ ref('dim_intersections') }} i
    on c.intersection_cnn = i.intersection_cnn
left join {{ ref('dim_street_blocks') }} b
    on g.block_cnn = b.block_cnn
left join muni_by_block ms
    on g.block_cnn = ms.block_cnn
left join {{ ref('dim_weather_daily') }} w
    on c.weather_date = w.weather_date
