{{ config(materialized='table') }}

select
    route_object_id,
    route_name,
    line_abbr,
    direction,
    pattern_id,
    pattern_code,
    pattern_type,
    route_sub_type,
    'MTA' as department_code
from (
    select
        *,
        row_number() over (partition by route_object_id order by pattern_id asc) as rn
    from {{ ref('stg_muni_routes') }}
) t
where rn = 1
