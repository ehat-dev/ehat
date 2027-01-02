{{ config(materialized='table') }}

-- SFMTA Muni transit stops snapped onto the nearest SF street block (block_cnn) via 3x3 cell distance search,
-- enriched with surrogate geo_id, neighborhood-first precinct hierarchy, and district-consistent tenant_id.
with stops_dedup as (
    select *
    from (
        select
            *,
            row_number() over (partition by muni_stop_id order by stop_name asc, on_street asc) as rn
        from {{ ref('stg_muni_stops') }}
    ) t
    where rn = 1
),
{{ nearest_block_by_geo('stops_dedup', 'latitude', 'longitude', 'geo_nearest') }},
joined as (
    select
        s.muni_stop_id as muni_stop_id,
        s.stop_name as stop_name,
        s.on_street as on_street,
        s.at_street as at_street,
        s.latitude as latitude,
        s.longitude as longitude,
        g.mapped_block_cnn as block_cnn,
        b.neighborhood_id as neighborhood_id,
        coalesce(nullif(s.supervisor_district_num, 0), b.supervisor_district_num) as supervisor_district_num,
        b.precinct_id as block_precinct_id,
        b.tenant_id as block_tenant_id,
        s.stop_type as stop_type,
        s.accessibility_mask as accessibility_mask,
        s.orientation as orientation
    from stops_dedup s
    left join geo_nearest g
        on s.latitude = g.src_lat
       and s.longitude = g.src_lon
    left join {{ ref('dim_street_blocks') }} b
        on g.mapped_block_cnn = b.block_cnn
),
resolved as (
    select
        j.muni_stop_id as muni_stop_id,
        j.stop_name as stop_name,
        j.on_street as on_street,
        j.at_street as at_street,
        j.latitude as latitude,
        j.longitude as longitude,
        j.block_cnn as block_cnn,
        j.neighborhood_id as neighborhood_id,
        coalesce(nh.primary_precinct_id, j.block_precinct_id) as precinct_id,
        j.supervisor_district_num as supervisor_district_num,
        coalesce(
            nullif(nullif(sd.tenant_id, ''), 'tenant_sf_citywide'),
            nullif(nullif(nh.primary_tenant_id, ''), 'tenant_sf_citywide'),
            nullif(nullif(j.block_tenant_id, ''), 'tenant_sf_citywide'),
            'tenant_sf_citywide'
        ) as tenant_id,
        j.stop_type as stop_type,
        j.accessibility_mask as accessibility_mask,
        j.orientation as orientation
    from joined j
    left join {{ ref('dim_neighborhoods') }} nh
        on j.neighborhood_id = nh.neighborhood_id
    left join {{ ref('dim_supervisor_districts') }} sd
        on j.supervisor_district_num = sd.supervisor_district_num
)

select
    muni_stop_id,
    stop_name,
    on_street,
    at_street,
    latitude,
    longitude,
    block_cnn,
    neighborhood_id,
    precinct_id,
    supervisor_district_num,
    {{ geo_surrogate_id('block_cnn', 'neighborhood_id', 'precinct_id', 'supervisor_district_num') }} as geo_id,
    tenant_id,
    stop_type,
    accessibility_mask,
    orientation
from resolved
