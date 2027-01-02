{{ config(materialized='table', schema='sf_civic_marts') }}

-- Each fact is summed to month x airline x market before they meet; a row-level join would multiply passengers.
with combined as (
    select
        activity_month,
        airline_name,
        geo_summary,
        is_matched_month,
        1 as passenger_rows,
        0 as landing_rows,
        case when activity_type_code = 'Deplaned' then passenger_count else 0 end as deplaned_passengers,
        case when activity_type_code = 'Enplaned' then passenger_count else 0 end as enplaned_passengers,
        case when activity_type_code = 'Thru / Transit' then passenger_count else 0 end as transit_passengers,
        0 as landings,
        0 as passenger_landings,
        0 as landed_weight_lb
    from {{ ref('fct_sfo_passengers') }}

    union all

    select
        activity_month,
        airline_name,
        geo_summary,
        is_matched_month,
        0 as passenger_rows,
        1 as landing_rows,
        0 as deplaned_passengers,
        0 as enplaned_passengers,
        0 as transit_passengers,
        landing_count as landings,
        case when landing_aircraft_type = 'Passenger' then landing_count else 0 end as passenger_landings,
        landed_weight_lb
    from {{ ref('fct_sfo_landings') }}
),
monthly as (
    select
        activity_month,
        airline_name,
        geo_summary,
        max(is_matched_month) as is_matched_month,
        max(passenger_rows) as has_passengers,
        max(landing_rows) as has_landings,
        {{ environment_cast_int('sum(deplaned_passengers)') }} as deplaned_passengers,
        {{ environment_cast_int('sum(enplaned_passengers)') }} as enplaned_passengers,
        {{ environment_cast_int('sum(transit_passengers)') }} as transit_passengers,
        {{ environment_cast_int('sum(landings)') }} as landings,
        {{ environment_cast_int('sum(passenger_landings)') }} as passenger_landings,
        {{ environment_cast_int('sum(landed_weight_lb)') }} as landed_weight_lb
    from combined
    group by activity_month, airline_name, geo_summary
)

select
    activity_month,
    airline_name,
    geo_summary,
    is_matched_month,
    -- Preserve missing airline/market cells and unpublished months. A published row can still have zero traffic.
    case when has_passengers = 1 then m.deplaned_passengers end as deplaned_passengers,
    case when has_passengers = 1 then m.enplaned_passengers end as enplaned_passengers,
    case when has_passengers = 1 then m.transit_passengers end as transit_passengers,
    case when has_landings = 1 then m.landings end as landings,
    case when has_landings = 1 then m.passenger_landings end as passenger_landings,
    case when has_landings = 1 then m.landed_weight_lb end as landed_weight_lb,
    case when is_matched_month = 1 and has_passengers = 1 and has_landings = 1
         then {{ cast_dbl('m.deplaned_passengers') }} / nullif(m.passenger_landings, 0) end as deplaned_per_passenger_landing
from monthly m
