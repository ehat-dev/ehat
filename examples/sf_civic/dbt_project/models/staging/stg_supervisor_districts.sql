{{ config(materialized='view') }}

select
    nullif({{ to_int('supdistpad') }}, 0) as supervisor_district_num,
    {{ norm_str('supdist') }} as district_label
from {{ source('sf_civic_raw', 'raw_supervisor_districts') }}
where nullif({{ to_int('supdistpad') }}, 0) is not null
