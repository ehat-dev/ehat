{{ config(materialized='incremental', unique_key='passenger_row_id') }}

select
    {{ row_key(['activity_month', 'operating_airline', 'airline_name', 'geo_region', 'activity_type_code', 'terminal', 'boarding_area']) }} as passenger_row_id,
    activity_month,
    airline_name,
    airline_iata_code,
    operating_airline,
    geo_summary,
    geo_region,
    activity_type_code,
    price_category_code,
    terminal,
    boarding_area,
    passenger_count,
    -- The two files are published separately, so one can cover a month the other does not yet have.
    {{ bool_flag('activity_month in (select activity_month from ' ~ ref('stg_sfo_landings') ~ ')') }} as is_matched_month,
    'AIR' as department_code
from {{ ref('stg_sfo_passengers') }}
