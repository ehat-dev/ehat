{{ config(materialized='incremental', unique_key='dispatch_row_id') }}

-- SF Fire & EMS dispatched calls with response-time SLAs mapped via 3x3 nearest-block snapping,
-- neighborhood-first precinct hierarchy, surrogate geo_id, and district-consistent tenant_id.
with dedup as (
    select *
    from (
        select
            *,
            row_number() over (
                partition by dispatch_row_id
                order by available_ts desc nulls last, on_scene_ts desc nulls last, received_ts desc nulls last, dispatch_row_id asc
            ) as rn
        from {{ ref('stg_fire_ems_calls') }}
    ) t
    where rn = 1
),
{{ nearest_block_by_geo('dedup', 'latitude', 'longitude', 'geo_nearest') }},
enriched as (
    select
        f.dispatch_row_id as dispatch_row_id,
        f.call_number as call_number,
        f.incident_number as incident_number,
        f.unit_id as unit_id,
        f.unit_type as unit_type,
        f.call_type as call_type,
        f.call_type_group as call_type_group,
        f.priority as priority,
        f.final_priority as final_priority,
        f.call_date as call_date,
        f.received_ts as received_ts,
        f.dispatch_ts as dispatch_ts,
        f.on_scene_ts as on_scene_ts,
        f.available_ts as available_ts,
        gb.mapped_block_cnn as block_cnn,
        coalesce(nh_own.neighborhood_id, b.neighborhood_id) as neighborhood_id,
        b.precinct_id as block_precinct_id,
        coalesce(f.supervisor_district_num, b.supervisor_district_num) as supervisor_district_num,
        b.tenant_id as block_tenant_id,
        f.battalion as battalion,
        f.station_area as station_area,
        f.zip_code as zip_code,
        f.is_als_unit as is_als_unit,
        f.number_of_alarms as number_of_alarms,
        f.normalized_address as normalized_address,
        f.latitude as latitude,
        f.longitude as longitude
    from dedup f
    left join geo_nearest gb
        on f.latitude = gb.src_lat
       and f.longitude = gb.src_lon
    left join {{ ref('dim_street_blocks') }} b
        on gb.mapped_block_cnn = b.block_cnn
    left join {{ ref('dim_neighborhoods') }} nh_own
        on f.neighborhood_name = nh_own.neighborhood_name
),
resolved as (
    select
        e.dispatch_row_id as dispatch_row_id,
        e.call_number as call_number,
        e.incident_number as incident_number,
        e.unit_id as unit_id,
        e.unit_type as unit_type,
        e.call_type as call_type,
        e.call_type_group as call_type_group,
        e.priority as priority,
        e.final_priority as final_priority,
        e.call_date as call_date,
        w.weather_date as weather_date,
        e.received_ts as received_ts,
        e.dispatch_ts as dispatch_ts,
        e.on_scene_ts as on_scene_ts,
        e.available_ts as available_ts,
        case
            when e.dispatch_ts is not null and e.received_ts is not null and e.dispatch_ts >= e.received_ts
            then {{ diff_seconds('e.received_ts', 'e.dispatch_ts') }}
            else null
        end as dispatch_delay_seconds,
        case
            when e.on_scene_ts is not null and e.received_ts is not null and e.on_scene_ts >= e.received_ts
            then {{ diff_seconds('e.received_ts', 'e.on_scene_ts') }}
            else null
        end as response_time_seconds,
        e.block_cnn as block_cnn,
        e.neighborhood_id as neighborhood_id,
        coalesce(nh.primary_precinct_id, e.block_precinct_id) as precinct_id,
        e.supervisor_district_num as supervisor_district_num,
        coalesce(
            nullif(nullif(sd.tenant_id, ''), 'tenant_sf_citywide'),
            nullif(nullif(nh.primary_tenant_id, ''), 'tenant_sf_citywide'),
            nullif(nullif(e.block_tenant_id, ''), 'tenant_sf_citywide'),
            'tenant_sf_citywide'
        ) as tenant_id,
        e.battalion as battalion,
        e.station_area as station_area,
        e.zip_code as zip_code,
        e.is_als_unit as is_als_unit,
        e.number_of_alarms as number_of_alarms,
        e.normalized_address as normalized_address,
        e.latitude as latitude,
        e.longitude as longitude
    from enriched e
    left join {{ ref('dim_neighborhoods') }} nh
        on e.neighborhood_id = nh.neighborhood_id
    left join {{ ref('dim_supervisor_districts') }} sd
        on e.supervisor_district_num = sd.supervisor_district_num
    left join {{ ref('dim_weather_daily') }} w
        on e.call_date = w.weather_date
)

select
    dispatch_row_id,
    call_number,
    incident_number,
    unit_id,
    unit_type,
    call_type,
    call_type_group,
    priority,
    final_priority,
    call_date,
    weather_date,
    received_ts,
    dispatch_ts,
    on_scene_ts,
    available_ts,
    dispatch_delay_seconds,
    response_time_seconds,
    block_cnn,
    neighborhood_id,
    precinct_id,
    supervisor_district_num,
    {{ geo_surrogate_id('block_cnn', 'neighborhood_id', 'precinct_id', 'supervisor_district_num') }} as geo_id,
    tenant_id,
    battalion,
    station_area,
    zip_code,
    is_als_unit,
    number_of_alarms,
    normalized_address,
    latitude,
    longitude
from resolved
