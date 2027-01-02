{{ config(materialized='view') }}

select
    {{ norm_str('row_id') }} as roll_row_id,
    {{ to_int('closed_roll_year') }} as closed_roll_year,
    {{ parcel_normalize('parcel_number') }} as parcel_number,
    {{ norm_upper('block') }} as block,
    {{ norm_upper('lot') }} as lot,
    {{ norm_str('use_code') }} as use_code,
    {{ norm_str('use_definition') }} as use_definition,
    {{ norm_str('property_class_code') }} as property_class_code,
    {{ norm_str('property_class_code_definition') }} as property_class_desc,
    {{ to_int('year_property_built') }} as year_built,
    {{ to_int('number_of_units') }} as number_of_units,
    {{ to_dbl('property_area') }} as property_area_sqft,
    {{ to_dbl('lot_area') }} as lot_area_sqft,
    {{ norm_str('zoning_code') }} as zoning_code,
    {{ norm_str('exemption_code') }} as exemption_code,
    {{ to_dec('misc_exemption_value', 18, 2) }} as misc_exemption_usd,
    {{ to_dec('homeowner_exemption_value', 18, 2) }} as homeowner_exemption_usd,
    {{ property_known_date(to_dt('current_sales_date')) }} as last_transfer_date,
    {{ to_dec('assessed_land_value', 18, 2) }} as assessed_land_usd,
    {{ to_dec('assessed_improvement_value', 18, 2) }} as assessed_improvement_usd,
    {{ to_dec('assessed_fixtures_value', 18, 2) }} as assessed_fixtures_usd,
    {{ to_dec('assessed_personal_property_value', 18, 2) }} as assessed_personal_property_usd,
    {{ norm_neighborhood('analysis_neighborhood') }} as neighborhood_name,
    nullif({{ to_int('supervisor_district') }}, 0) as supervisor_district_num
from {{ source('sf_civic_raw', 'raw_property_tax_rolls') }}
where {{ norm_str('row_id') }} is not null
  and {{ to_int('closed_roll_year') }} is not null
  and {{ property_known_roll(to_int('closed_roll_year')) }}
