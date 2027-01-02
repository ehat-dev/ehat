{{ config(materialized='view') }}

select
    {{ sha256_hex(
        "coalesce("
        ~ norm_str('uniqueid')
        ~ ", concat(coalesce(" ~ norm_str('ttxid') ~ ", ''), '|', coalesce(" ~ norm_str('certificate_number') ~ ", '')))"
    ) }} as business_location_id,
    {{ norm_str('certificate_number') }} as certificate_number,
    {{ norm_str('ttxid') }} as business_account_id,
    {{ norm_upper('full_business_address') }} as normalized_address,
    {{ norm_str('business_zip') }} as zip_code,
    {{ norm_neighborhood('neighborhoods_analysis_boundaries') }} as neighborhood_name,
    nullif({{ to_int('supervisor_district') }}, 0) as supervisor_district_num,
    {{ to_dbl('latitude') }} as latitude,
    {{ to_dbl('longitude') }} as longitude,
    {{ to_dt('dba_start_date') }} as dba_start_date,
    {{ to_dt('dba_end_date') }} as dba_end_date,
    {{ to_dt('location_start_date') }} as location_start_date,
    {{ to_dt('location_end_date') }} as location_end_date,
    {{ norm_str('self_reported_naics_code') }} as naics_code,
    {{ to_bool_flag('parking_tax') }} as has_parking_tax,
    {{ to_bool_flag('transient_occupancy_tax') }} as has_hotel_tax,
    -- DataSF g8m3-pdis marks admin closures with '***Administratively Closed' (non-null non-false string)
    {{ bool_flag(norm_str('administratively_closed') ~ " is not null and lower(" ~ norm_str('administratively_closed') ~ ") not in ('false', '0', 'n', 'no')") }} as is_admin_closed
from {{ source('sf_civic_raw', 'raw_businesses') }}
where {{ norm_str('uniqueid') }} is not null
