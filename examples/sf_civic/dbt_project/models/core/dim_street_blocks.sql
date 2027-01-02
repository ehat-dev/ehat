{{ config(materialized='table') }}

-- Every street block between two intersections in San Francisco (keyed by block_cnn),
-- enriched with Bike Network facilities (ranked by protection level), deduplicated parking meter density,
-- and conformed region/precinct/tenant hierarchy.
with blocks_dedup as (
    select *
    from (
        select
            *,
            row_number() over (
                partition by block_cnn
                order by active_flag desc nulls last, street_name asc nulls last, from_street asc nulls last, to_street asc nulls last, block_cnn asc
            ) as rn
        from {{ ref('stg_street_blocks') }}
    ) t
    where rn = 1
),
bike_agg as (
    select
        block_cnn,
        count(*) as bike_facility_segments,
        -- Rank by physical protection level: CLASS IV (protected) > CLASS I (path) > CLASS II (lane) > CLASS III (sharrow)
        case min(
            case facility_type
                when 'CLASS IV' then 1
                when 'CLASS I' then 2
                when 'CLASS II' then 3
                when 'CLASS III' then 4
                else 9
            end
        )
            when 1 then 'CLASS IV'
            when 2 then 'CLASS I'
            when 3 then 'CLASS II'
            when 4 then 'CLASS III'
            else max(facility_type)
        end as bike_facility_type,
        max({{ bool_flag("facility_type in ('CLASS IV', 'CLASS I')") }}) as has_protected_bike_lane,
        max({{ bool_flag("buffered_flag in ('Y', 'YES', '1', 'TRUE')") }}) as has_buffered_bike_lane,
        max({{ bool_flag("greenwave_flag in ('Y', 'YES', '1', 'TRUE')") }}) as has_greenwave,
        sum(coalesce(segment_length_ft, 0.0)) as bike_lane_length_ft
    from {{ ref('stg_bike_network') }}
    group by block_cnn
),
meters_dedup as (
    select *
    from (
        select
            post_id,
            block_cnn,
            active_meter_flag,
            row_number() over (
                partition by post_id
                order by case when active_meter_flag = 'M' then 0 else 1 end asc, block_cnn asc, street_name asc
            ) as rn
        from {{ ref('stg_parking_meters') }}
    ) t
    where rn = 1
),
meter_agg as (
    select
        block_cnn,
        count(*) as parking_meter_count,
        sum({{ bool_flag("active_meter_flag = 'M'") }}) as active_parking_meter_count
    from meters_dedup
    where block_cnn is not null
    group by block_cnn
),
-- One row per block, written by scripts/precinct_geography.py at load. Empty when election precincts are not loaded.
election_precincts as (
    select
        point_key,
        election_precinct_id
    from {{ source('sf_civic_raw', '_sf_civic_precinct_assignments') }}
    where point_kind = 'block'
)

select
    b.block_cnn as block_cnn,
    b.street_name as street_name,
    b.street_base as street_base,
    b.street_type as street_type,
    b.from_intersection_cnn as from_intersection_cnn,
    b.to_intersection_cnn as to_intersection_cnn,
    b.from_street as from_street,
    b.to_street as to_street,
    concat(
        coalesce(b.street_name, 'UNKNOWN'),
        ' (', coalesce(b.from_street, '?'), ' to ', coalesce(b.to_street, '?'), ')'
    ) as block_label,
    b.street_class_code as street_class_code,
    b.oneway_code as oneway_code,
    b.left_from_addr as left_from_addr,
    b.left_to_addr as left_to_addr,
    b.right_from_addr as right_from_addr,
    b.right_to_addr as right_to_addr,
    -- Validated surrogate FKs against dim_neighborhoods and dim_police_precincts
    nh.neighborhood_id as neighborhood_id,
    nullif(b.supervisor_district_num, 0) as supervisor_district_num,
    nh.primary_precinct_id as precinct_id,
    ep.election_precinct_id as election_precinct_id,
    coalesce(nullif(sd.tenant_id, ''), nullif(nh.primary_tenant_id, ''), 'tenant_sf_citywide') as tenant_id,
    b.zip_code as zip_code,
    b.active_flag as active_flag,
    b.mid_lat as mid_lat,
    b.mid_lon as mid_lon,
    b.from_lat as from_lat,
    b.from_lon as from_lon,
    b.to_lat as to_lat,
    b.to_lon as to_lon,
    {{ geo_grid('b.mid_lat') }} as geo_grid_lat,
    {{ geo_grid('b.mid_lon') }} as geo_grid_lon,
    {{ bool_flag('bk.block_cnn is not null') }} as has_bike_lane,
    coalesce(bk.has_protected_bike_lane, 0) as has_protected_bike_lane,
    coalesce(bk.has_buffered_bike_lane, 0) as has_buffered_bike_lane,
    coalesce(bk.has_greenwave, 0) as has_greenwave,
    bk.bike_facility_type as bike_facility_type,
    coalesce(bk.bike_lane_length_ft, 0.0) as bike_lane_length_ft,
    coalesce(m.parking_meter_count, 0) as parking_meter_count,
    coalesce(m.active_parking_meter_count, 0) as active_parking_meter_count
from blocks_dedup b
left join bike_agg bk
    on b.block_cnn = bk.block_cnn
left join meter_agg m
    on b.block_cnn = m.block_cnn
left join {{ ref('dim_neighborhoods') }} nh
    on b.neighborhood_name = nh.neighborhood_name
left join {{ ref('dim_supervisor_districts') }} sd
    on nullif(b.supervisor_district_num, 0) = sd.supervisor_district_num
left join election_precincts ep
    on {{ to_str('b.block_cnn') }} = ep.point_key
