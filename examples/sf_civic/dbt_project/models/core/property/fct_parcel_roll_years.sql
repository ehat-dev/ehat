{{ config(materialized='incremental', unique_key='parcel_roll_key') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- Integer bitmap keys use one disjoint sequence per tenant. Only the public tenant dimension determines
-- the stride and offset. Adding another tenant's parcels cannot change our ranks or expose their count.
-- Break digest ties with the original value to preserve exact distinct counts even on a collision.
with tenant_slots as (
    select
        tenant_id,
        row_number() over (order by tenant_id) as slot,
        count(*) over () as stride
    from {{ ref('dim_tenants') }}
),
keyed as (
    select
        r.closed_roll_year as closed_roll_year,
        r.roll_start_date as roll_start_date,
        r.geo_id as geo_id,
        r.tenant_id as tenant_id,
        cast(
            (dense_rank() over (
                partition by r.tenant_id
                order by {{ md5_hex("concat(r.tenant_id, '|', r.parcel_number)") }}, r.parcel_number
            ) - 1) * s.stride + s.slot
            as {{ 'bigint' if target.type != 'clickhouse' else 'Int64' }}) as parcel_key
    from {{ ref('int_property_tax_rolls') }} r
    inner join tenant_slots s on r.tenant_id = s.tenant_id
)

select
    k.parcel_key * 10000 + k.closed_roll_year as parcel_roll_key,
    k.parcel_key as parcel_key,
    k.closed_roll_year as closed_roll_year,
    k.roll_start_date as roll_start_date,
    k.geo_id as geo_id,
    k.tenant_id as tenant_id,
    'ASR' as department_code
from keyed k
