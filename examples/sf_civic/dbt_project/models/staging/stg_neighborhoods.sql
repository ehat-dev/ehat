{{ config(materialized='view') }}

select
    {{ norm_neighborhood('nhood') }} as neighborhood_name,
    {{ to_dbl('sum_acres') }} as area_acres,
    {{ to_dbl('sum_sqmi') }} as area_sq_miles
from {{ source('sf_civic_raw', 'raw_neighborhoods') }}
where {{ norm_neighborhood('nhood') }} is not null
