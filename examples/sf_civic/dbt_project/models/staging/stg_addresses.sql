{{ config(materialized='view') }}

select
    {{ to_int('eas_address_id') }} as eas_address_id,
    {{ to_int('eas_baseid') }} as eas_base_id,
    {{ norm_upper('address') }} as normalized_address,
    {{ to_int('address_number') }} as address_number,
    {{ norm_upper('street_name') }} as street_name,
    {{ norm_upper('street_type') }} as street_type,
    {{ to_int('cnn') }} as block_cnn,
    {{ norm_str('parcel_number') }} as parcel_number,
    {{ norm_neighborhood('nhood') }} as neighborhood_name,
    nullif({{ to_int('supdistpad') }}, 0) as supervisor_district_num,
    {{ norm_str('zip_code') }} as zip_code,
    {{ to_dbl('latitude') }} as latitude,
    {{ to_dbl('longitude') }} as longitude
from {{ source('sf_civic_raw', 'raw_addresses') }}
where {{ to_int('eas_address_id') }} is not null
