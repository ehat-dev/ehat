{{ config(materialized='view') }}

select
    {{ to_dt('activity_period_start_date') }} as activity_month,
    {{ norm_str('operating_airline') }} as operating_airline,
    {{ norm_str('operating_airline_iata_code') }} as operating_airline_iata_code,
    {{ norm_str('published_airline') }} as airline_name,
    {{ norm_str('published_airline_iata_code') }} as airline_iata_code,
    {{ norm_str('geo_summary') }} as geo_summary,
    {{ norm_str('geo_region') }} as geo_region,
    {{ norm_str('landing_aircraft_type') }} as landing_aircraft_type,
    {{ norm_str('aircraft_body_type') }} as aircraft_body_type,
    {{ norm_str('aircraft_manufacturer') }} as aircraft_manufacturer,
    {{ norm_str('aircraft_model') }} as aircraft_model,
    {{ to_int('landing_count') }} as landing_count,
    {{ to_int('total_landed_weight') }} as landed_weight_lb
from {{ source('sf_civic_environment_raw', 'raw_sfo_landings') }}
where {{ environment_month_has_ended(to_dt('activity_period_start_date')) }}
