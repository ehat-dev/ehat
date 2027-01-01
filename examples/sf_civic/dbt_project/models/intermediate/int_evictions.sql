{{ config(materialized='incremental', unique_key='eviction_id') }}

-- SF Rent Board eviction notices snapped via 3x3 nearest-block search & neighborhood-first hierarchy,
-- enriched with surrogate geo_id and district-consistent tenant_id.
with dedup as (
    select *
    from (
        select
            *,
            row_number() over (
                partition by eviction_id
                order by file_date desc nulls last, normalized_address asc nulls last, eviction_id asc
            ) as rn
        from {{ ref('stg_evictions') }}
    ) t
    where rn = 1
),
{{ nearest_block_by_geo('dedup', 'latitude', 'longitude', 'geo_nearest') }},
enriched as (
    select
        e.eviction_id as eviction_id,
        e.file_date as file_date,
        gb.mapped_block_cnn as block_cnn,
        coalesce(nh_own.neighborhood_id, b.neighborhood_id) as neighborhood_id,
        b.precinct_id as block_precinct_id,
        coalesce(e.supervisor_district_num, b.supervisor_district_num) as supervisor_district_num,
        b.tenant_id as block_tenant_id,
        e.zip_code as zip_code,
        e.is_non_payment as is_non_payment,
        e.is_breach as is_breach,
        e.is_nuisance as is_nuisance,
        e.is_owner_move_in as is_owner_move_in,
        e.is_ellis_act as is_ellis_act,
        e.is_capital_improvement as is_capital_improvement,
        e.latitude as latitude,
        e.longitude as longitude
    from dedup e
    left join geo_nearest gb
        on e.latitude = gb.src_lat
       and e.longitude = gb.src_lon
    left join {{ ref('dim_street_blocks') }} b
        on gb.mapped_block_cnn = b.block_cnn
    left join {{ ref('dim_neighborhoods') }} nh_own
        on e.neighborhood_name = nh_own.neighborhood_name
),
resolved as (
    select
        e.eviction_id as eviction_id,
        e.file_date as file_date,
        w.weather_date as weather_date,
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
        e.zip_code as zip_code,
        e.is_non_payment as is_non_payment,
        e.is_breach as is_breach,
        e.is_nuisance as is_nuisance,
        e.is_owner_move_in as is_owner_move_in,
        e.is_ellis_act as is_ellis_act,
        e.is_capital_improvement as is_capital_improvement,
        e.latitude as latitude,
        e.longitude as longitude
    from enriched e
    left join {{ ref('dim_neighborhoods') }} nh
        on e.neighborhood_id = nh.neighborhood_id
    left join {{ ref('dim_supervisor_districts') }} sd
        on e.supervisor_district_num = sd.supervisor_district_num
    left join {{ ref('dim_weather_daily') }} w
        on e.file_date = w.weather_date
)

select
    eviction_id,
    file_date,
    weather_date,
    block_cnn,
    neighborhood_id,
    precinct_id,
    supervisor_district_num,
    {{ geo_surrogate_id('block_cnn', 'neighborhood_id', 'precinct_id', 'supervisor_district_num') }} as geo_id,
    tenant_id,
    zip_code,
    is_non_payment,
    is_breach,
    is_nuisance,
    is_owner_move_in,
    is_ellis_act,
    is_capital_improvement,
    latitude,
    longitude
from resolved
