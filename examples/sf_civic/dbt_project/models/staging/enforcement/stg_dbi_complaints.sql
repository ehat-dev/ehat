{{ config(materialized='view') }}

select
    {{ norm_str('complaint_number') }} as complaint_number,
    {{ to_dt('date_filed') }} as date_filed,
    {{ to_dt('date_1st_nov_issued') }} as first_notice_date,
    {{ to_dt('date_2nd_nov_issued') }} as second_notice_date,
    {{ to_dt('date_final_warning_letter_issued') }} as final_warning_date,
    {{ to_dt('date_referred_to_city_attorney') }} as city_attorney_referral_date,
    {{ to_dt('director_hearing_date') }} as director_hearing_date,
    {{ to_dt('last_inspection_date') }} as last_inspection_date,
    {{ to_dt('date_abated') }} as abated_date,
    {{ to_dt('closed_date') }} as closed_date,
    {{ parcel_normalize('parcel_number') }} as parcel_number,
    {{ norm_str('status') }} as complaint_status,
    {{ norm_str('nov_type') }} as notice_type,
    {{ norm_str('receiving_division') }} as receiving_division,
    {{ norm_str('assigned_division') }} as assigned_division,
    {{ norm_str('zip_code') }} as zip_code,
    {{ norm_neighborhood('analysis_neighborhood') }} as neighborhood_name,
    nullif({{ to_int('supervisor_district') }}, 0) as district_num,
    {{ to_dbl('latitude') }} as latitude,
    {{ to_dbl('longitude') }} as longitude,
    {{ to_dt('data_as_of') }} as source_as_of_date
from {{ source('sf_civic_raw', 'raw_dbi_complaints') }}
where {{ norm_str('complaint_number') }} is not null
  and {{ to_dt('date_filed') }} is not null
