{{ config(materialized='incremental', unique_key='landing_row_id') }}

select
    landing_row_id,
    activity_month,
    airline_name,
    airline_iata_code,
    operating_airline,
    geo_summary,
    geo_region,
    landing_aircraft_type,
    aircraft_body_type,
    aircraft_manufacturer,
    aircraft_model,
    landing_count,
    landed_weight_lb,
    -- The two files are published separately, so one can cover a month the other does not yet have.
    {{ bool_flag('activity_month in (select activity_month from ' ~ ref('stg_sfo_passengers') ~ ')') }} as is_matched_month,
    'AIR' as department_code
from {{ ref('int_sfo_landings') }}
