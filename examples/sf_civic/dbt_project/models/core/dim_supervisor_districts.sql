{{ config(materialized='table') }}

with dedup as (
    select
        supervisor_district_num,
        {{ any_non_null('district_label') }} as district_label
    from {{ ref('stg_supervisor_districts') }}
    group by supervisor_district_num
)

select
    supervisor_district_num,
    district_label,
    case
        when supervisor_district_num in (1, 2, 3, 4) then 'tenant_sf_north_west'
        when supervisor_district_num in (5, 6, 8, 9) then 'tenant_sf_central'
        when supervisor_district_num in (7, 10, 11) then 'tenant_sf_south'
        else 'tenant_sf_citywide'
    end as tenant_id
from dedup
