{{ config(materialized='table') }}

-- SFMTA parking meters keyed by post_id with validated block_cnn, active-first deduplication,
-- surrogate neighborhood_id / precinct_id FKs, and district-consistent tenant_id.
with dedup as (
    select *
    from (
        select
            *,
            row_number() over (
                partition by post_id
                order by case when active_meter_flag = 'M' then 0 else 1 end asc, block_cnn asc, street_name asc
            ) as rn
        from {{ ref('stg_parking_meters') }}
    ) t
    where rn = 1
),
joined as (
    select
        m.post_id as post_id,
        b.block_cnn as block_cnn,
        m.street_name as street_name,
        m.street_num as street_num,
        coalesce(nh_own.neighborhood_id, b.neighborhood_id) as neighborhood_id,
        coalesce(nullif(m.supervisor_district_num, 0), b.supervisor_district_num) as supervisor_district_num,
        b.precinct_id as block_precinct_id,
        b.tenant_id as block_tenant_id,
        m.cap_color as cap_color,
        m.meter_type as meter_type,
        m.meter_vendor as meter_vendor,
        m.active_meter_flag as active_meter_flag,
        m.on_offstreet_type as on_offstreet_type,
        m.pm_district_id as pm_district_id,
        m.latitude as latitude,
        m.longitude as longitude
    from dedup m
    left join {{ ref('dim_street_blocks') }} b
        on m.block_cnn = b.block_cnn
    left join {{ ref('dim_neighborhoods') }} nh_own
        on m.neighborhood_name = nh_own.neighborhood_name
)

select
    j.post_id as post_id,
    j.block_cnn as block_cnn,
    j.street_name as street_name,
    j.street_num as street_num,
    j.neighborhood_id as neighborhood_id,
    j.supervisor_district_num as supervisor_district_num,
    coalesce(nh.primary_precinct_id, j.block_precinct_id) as precinct_id,
    coalesce(
        nullif(nullif(sd.tenant_id, ''), 'tenant_sf_citywide'),
        nullif(nullif(nh.primary_tenant_id, ''), 'tenant_sf_citywide'),
        nullif(nullif(j.block_tenant_id, ''), 'tenant_sf_citywide'),
        'tenant_sf_citywide'
    ) as tenant_id,
    j.cap_color as cap_color,
    j.meter_type as meter_type,
    j.meter_vendor as meter_vendor,
    j.active_meter_flag as active_meter_flag,
    j.on_offstreet_type as on_offstreet_type,
    j.pm_district_id as pm_district_id,
    j.latitude as latitude,
    j.longitude as longitude,
    'MTA' as department_code
from joined j
left join {{ ref('dim_neighborhoods') }} nh
    on j.neighborhood_id = nh.neighborhood_id
left join {{ ref('dim_supervisor_districts') }} sd
    on j.supervisor_district_num = sd.supervisor_district_num
