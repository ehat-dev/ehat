{{ config(materialized='view') }}

select
    {{ to_dt('activity_period_start_date') }} as activity_month,
    {{ norm_str('operating_airline') }} as operating_airline,
    {{ norm_str('operating_airline_iata_code') }} as operating_airline_iata_code,
    {{ norm_str('published_airline') }} as airline_name,
    {{ norm_str('published_airline_iata_code') }} as airline_iata_code,
    {{ norm_str('geo_summary') }} as geo_summary,
    {{ norm_str('geo_region') }} as geo_region,
    {{ norm_str('activity_type_code') }} as activity_type_code,
    {{ norm_str('price_category_code') }} as price_category_code,
    {{ norm_str('terminal') }} as terminal,
    {{ norm_str('boarding_area') }} as boarding_area,
    {{ to_int('passenger_count') }} as passenger_count
from {{ source('sf_civic_environment_raw', 'raw_sfo_passengers') }}
where {{ environment_month_has_ended(to_dt('activity_period_start_date')) }}
