{{ config(materialized='incremental', unique_key='crash_id') }}

-- Vision Zero injury traffic crashes natively keyed to validated intersection_cnn,
-- snapped to block_cnn, and enriched with surrogate geo_id & district-consistent tenant_id.
with dedup as (
    select *
    from (
        select
            *,
            row_number() over (
                partition by crash_id
                order by updated_ts desc nulls last, collision_ts desc nulls last, case_id asc nulls last, crash_id asc
            ) as rn
        from {{ ref('stg_traffic_crashes') }}
    ) t
    where rn = 1
),
{{ street_crossing_ctes() }},
int_to_block as (
    select node_id as intersection_cnn, min(block_cnn) as mapped_block_cnn
    from legs
    group by node_id
),
{{ nearest_block_by_geo('dedup', 'latitude', 'longitude', 'geo_nearest') }},
enriched as (
    select
        c.crash_id as crash_id,
        c.case_id as case_id,
        c.collision_ts as collision_ts,
        coalesce(c.updated_ts, c.collision_ts, {{ to_ts('c.collision_date') }}) as updated_ts,
        c.collision_date as collision_date,
        c.intersection_cnn as raw_intersection_cnn,
        i.intersection_cnn as intersection_cnn,
        coalesce(ib.mapped_block_cnn, gb.mapped_block_cnn) as block_cnn,
        coalesce(nh_own.neighborhood_id, i.neighborhood_id, b.neighborhood_id) as neighborhood_id,
        p_own.precinct_id as own_precinct_id,
        i.precinct_id as int_precinct_id,
        b.precinct_id as block_precinct_id,
        coalesce(c.supervisor_district_num, i.supervisor_district_num, b.supervisor_district_num) as supervisor_district_num,
        i.tenant_id as int_tenant_id,
        b.tenant_id as block_tenant_id,
        c.collision_severity as collision_severity,
        c.number_injured as number_injured,
        c.number_killed as number_killed,
        c.party1_type as party1_type,
        c.party2_type as party2_type,
        c.dph_collision_group_desc as dph_collision_group_desc,
        c.collision_type as collision_type,
        c.party_at_fault as party_at_fault,
        c.lighting_condition as lighting_condition,
        c.road_surface as road_surface,
        c.control_device as control_device,
        c.primary_road as primary_road,
        c.secondary_road as secondary_road,
        c.intersection_label as intersection_label,
        c.latitude as latitude,
        c.longitude as longitude
    from dedup c
    -- A named intersection can supply the missing CNN only on an otherwise
    -- unlocated report. Use the same representative block as an explicit CNN.
    left join crossings ni
        on c.intersection_cnn is null and c.latitude is null and c.longitude is null
       and c.neighborhood_name is null and c.precinct_name is null and c.supervisor_district_num is null
       and c.intersection_label like 'INTERSECTION%'
       and c.primary_road = ni.road_a
       and c.secondary_road = ni.road_b
    left join {{ ref('dim_intersections') }} i
        on coalesce(c.intersection_cnn, ni.crossing_id) = i.intersection_cnn
    left join int_to_block ib
        on i.intersection_cnn = ib.intersection_cnn
    left join geo_nearest gb
        on c.latitude = gb.src_lat
       and c.longitude = gb.src_lon
    left join {{ ref('dim_street_blocks') }} b
        on coalesce(ib.mapped_block_cnn, gb.mapped_block_cnn) = b.block_cnn
    left join {{ ref('dim_neighborhoods') }} nh_own
        on c.neighborhood_name = nh_own.neighborhood_name
    left join {{ ref('dim_police_precincts') }} p_own
        on c.precinct_name = p_own.precinct_name
),
resolved as (
    select
        e.crash_id as crash_id,
        e.case_id as case_id,
        e.collision_ts as collision_ts,
        e.updated_ts as updated_ts,
        e.collision_date as collision_date,
        w.weather_date as weather_date,
        e.raw_intersection_cnn as raw_intersection_cnn,
        e.intersection_cnn as intersection_cnn,
        e.block_cnn as block_cnn,
        e.neighborhood_id as neighborhood_id,
        coalesce(e.own_precinct_id, nh.primary_precinct_id, e.int_precinct_id, e.block_precinct_id) as precinct_id,
        e.supervisor_district_num as supervisor_district_num,
        coalesce(
            nullif(nullif(sd.tenant_id, ''), 'tenant_sf_citywide'),
            nullif(nullif(nh.primary_tenant_id, ''), 'tenant_sf_citywide'),
            nullif(nullif(e.int_tenant_id, ''), 'tenant_sf_citywide'),
            nullif(nullif(e.block_tenant_id, ''), 'tenant_sf_citywide'),
            'tenant_sf_citywide'
        ) as tenant_id,
        e.collision_severity as collision_severity,
        e.number_injured as number_injured,
        e.number_killed as number_killed,
        {{ bool_flag('e.number_killed > 0') }} as is_fatal_crash,
        {{ bool_flag("lower(coalesce(e.party1_type, '')) like '%pedestrian%' or lower(coalesce(e.party2_type, '')) like '%pedestrian%' or lower(coalesce(e.dph_collision_group_desc, '')) like '%pedestrian%'") }} as involves_pedestrian,
        {{ bool_flag("lower(coalesce(e.party1_type, '')) like '%bicycl%' or lower(coalesce(e.party2_type, '')) like '%bicycl%' or lower(coalesce(e.dph_collision_group_desc, '')) like '%bicycl%'") }} as involves_cyclist,
        e.collision_type as collision_type,
        e.dph_collision_group_desc as dph_collision_group_desc,
        e.party1_type as party1_type,
        e.party2_type as party2_type,
        e.party_at_fault as party_at_fault,
        e.lighting_condition as lighting_condition,
        e.road_surface as road_surface,
        e.control_device as control_device,
        e.primary_road as primary_road,
        e.secondary_road as secondary_road,
        e.intersection_label as intersection_label,
        e.latitude as latitude,
        e.longitude as longitude
    from enriched e
    left join {{ ref('dim_neighborhoods') }} nh
        on e.neighborhood_id = nh.neighborhood_id
    left join {{ ref('dim_supervisor_districts') }} sd
        on e.supervisor_district_num = sd.supervisor_district_num
    left join {{ ref('dim_weather_daily') }} w
        on e.collision_date = w.weather_date
)

select
    crash_id,
    case_id,
    collision_ts,
    updated_ts,
    collision_date,
    weather_date,
    raw_intersection_cnn,
    intersection_cnn,
    block_cnn,
    neighborhood_id,
    precinct_id,
    supervisor_district_num,
    {{ geo_surrogate_id('block_cnn', 'neighborhood_id', 'precinct_id', 'supervisor_district_num') }} as geo_id,
    tenant_id,
    collision_severity,
    number_injured,
    number_killed,
    is_fatal_crash,
    involves_pedestrian,
    involves_cyclist,
    collision_type,
    dph_collision_group_desc,
    party1_type,
    party2_type,
    party_at_fault,
    lighting_condition,
    road_surface,
    control_device,
    primary_road,
    secondary_road,
    intersection_label,
    latitude,
    longitude
from resolved
