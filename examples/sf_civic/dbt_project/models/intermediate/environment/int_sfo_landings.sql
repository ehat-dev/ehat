{{ config(materialized='incremental', unique_key='landing_row_id') }}

-- The publisher blanks the aircraft version, so two variants share every dimension. Their rows are summed, never deduplicated.
select
    {{ row_key([
        'activity_month', 'operating_airline', 'operating_airline_iata_code', 'airline_name', 'airline_iata_code',
        'geo_summary', 'geo_region', 'landing_aircraft_type', 'aircraft_body_type', 'aircraft_manufacturer', 'aircraft_model',
    ]) }} as landing_row_id,
    activity_month,
    operating_airline,
    operating_airline_iata_code,
    airline_name,
    airline_iata_code,
    geo_summary,
    geo_region,
    landing_aircraft_type,
    aircraft_body_type,
    aircraft_manufacturer,
    aircraft_model,
    {{ environment_cast_int('sum(landing_count)') }} as landing_count,
    {{ environment_cast_int('sum(landed_weight_lb)') }} as landed_weight_lb
from {{ ref('stg_sfo_landings') }}
group by
    activity_month, operating_airline, operating_airline_iata_code, airline_name, airline_iata_code,
    geo_summary, geo_region, landing_aircraft_type, aircraft_body_type, aircraft_manufacturer, aircraft_model
