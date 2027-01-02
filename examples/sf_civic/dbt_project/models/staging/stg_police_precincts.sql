{{ config(materialized='view') }}

select
    {{ norm_upper('district') }} as precinct_name,
    {{ norm_str('company') }} as company_code,
    {{ to_dbl('shape_area') }} as shape_area
from {{ source('sf_civic_raw', 'raw_police_precincts') }}
where {{ norm_upper('district') }} is not null
