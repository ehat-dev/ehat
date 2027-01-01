{{ config(materialized='view') }}

select
    {{ to_int('objectid') }} as route_object_id,
    {{ norm_str('route_name') }} as route_name,
    {{ norm_str('lineabbr') }} as line_abbr,
    {{ norm_upper('direction') }} as direction,
    {{ to_int('patternid') }} as pattern_id,
    {{ norm_str('pattern') }} as pattern_code,
    {{ norm_str('pattern_type') }} as pattern_type,
    {{ norm_str('sub_type') }} as route_sub_type
from {{ source('sf_civic_raw', 'raw_muni_routes') }}
where {{ to_int('objectid') }} is not null
