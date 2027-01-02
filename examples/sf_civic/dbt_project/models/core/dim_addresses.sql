{{ config(materialized='incremental', unique_key='eas_address_id') }}

-- Normalized SF Enterprise Addressing System mapping street addresses -> validated block_cnn
-- and surrogate neighborhood_id / precinct_id FKs.
with dedup as (
    select *
    from (
        select
            *,
            row_number() over (partition by eas_address_id order by block_cnn asc, normalized_address asc) as rn
        from {{ ref('stg_addresses') }}
    ) t
    where rn = 1
),
joined as (
    select
        a.eas_address_id as eas_address_id,
        a.eas_base_id as eas_base_id,
        a.normalized_address as normalized_address,
        a.address_number as address_number,
        a.street_name as street_name,
        a.street_type as street_type,
        b.block_cnn as block_cnn,
        a.parcel_number as parcel_number,
        coalesce(nh_own.neighborhood_id, b.neighborhood_id) as neighborhood_id,
        coalesce(nullif(a.supervisor_district_num, 0), b.supervisor_district_num) as supervisor_district_num,
        b.precinct_id as block_precinct_id,
        b.tenant_id as block_tenant_id,
        a.zip_code as zip_code,
        a.latitude as latitude,
        a.longitude as longitude
    from dedup a
    left join {{ ref('dim_street_blocks') }} b
        on a.block_cnn = b.block_cnn
    left join {{ ref('dim_neighborhoods') }} nh_own
        on a.neighborhood_name = nh_own.neighborhood_name
)

select
    j.eas_address_id as eas_address_id,
    j.eas_base_id as eas_base_id,
    j.normalized_address as normalized_address,
    j.address_number as address_number,
    j.street_name as street_name,
    j.street_type as street_type,
    j.block_cnn as block_cnn,
    j.parcel_number as parcel_number,
    j.neighborhood_id as neighborhood_id,
    j.supervisor_district_num as supervisor_district_num,
    coalesce(nh.primary_precinct_id, j.block_precinct_id) as precinct_id,
    coalesce(
        nullif(nullif(sd.tenant_id, ''), 'tenant_sf_citywide'),
        nullif(nullif(nh.primary_tenant_id, ''), 'tenant_sf_citywide'),
        nullif(nullif(j.block_tenant_id, ''), 'tenant_sf_citywide'),
        'tenant_sf_citywide'
    ) as tenant_id,
    j.zip_code as zip_code,
    j.latitude as latitude,
    j.longitude as longitude
from joined j
left join {{ ref('dim_neighborhoods') }} nh
    on j.neighborhood_id = nh.neighborhood_id
left join {{ ref('dim_supervisor_districts') }} sd
    on j.supervisor_district_num = sd.supervisor_district_num
