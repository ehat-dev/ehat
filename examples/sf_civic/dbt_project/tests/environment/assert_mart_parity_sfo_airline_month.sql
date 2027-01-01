-- The mart must match each fact summed on its own to month x published airline x market.
with passengers as (
    select
        activity_month, airline_name, geo_summary,
        sum(case when activity_type_code = 'Deplaned' then passenger_count else 0 end) as deplaned,
        sum(case when activity_type_code = 'Enplaned' then passenger_count else 0 end) as enplaned,
        sum(case when activity_type_code = 'Thru / Transit' then passenger_count else 0 end) as transit
    from {{ ref('fct_sfo_passengers') }}
    group by activity_month, airline_name, geo_summary
),
landings as (
    select
        activity_month, airline_name, geo_summary,
        sum(landing_count) as landings,
        sum(case when landing_aircraft_type = 'Passenger' then landing_count else 0 end) as passenger_landings,
        sum(landed_weight_lb) as landed_weight_lb
    from {{ ref('fct_sfo_landings') }}
    group by activity_month, airline_name, geo_summary
),
keys as (
    select activity_month, airline_name, geo_summary from passengers
    union distinct
    select activity_month, airline_name, geo_summary from landings
),
expected as (
    select
        k.activity_month as activity_month,
        k.airline_name as airline_name,
        k.geo_summary as geo_summary,
        case when k.activity_month in (select activity_month from passengers)
                   and k.activity_month in (select activity_month from landings) then 1 else 0 end as matched,
        p.deplaned as deplaned,
        case when p.airline_name is not null and l.passenger_landings > 0 then 1 else 0 end as has_ratio,
        p.enplaned as enplaned,
        p.transit as transit,
        l.landings as landings,
        l.passenger_landings as passenger_landings,
        l.landed_weight_lb as landed_weight_lb
    from keys k
    left join passengers p
        on k.activity_month = p.activity_month and k.airline_name = p.airline_name and k.geo_summary = p.geo_summary
    left join landings l
        on k.activity_month = l.activity_month and k.airline_name = l.airline_name and k.geo_summary = l.geo_summary
)
select e.activity_month, e.airline_name, e.geo_summary
from expected e
left join {{ ref('legacy_mart_sfo_airline_month') }} m
    on e.activity_month = m.activity_month and e.airline_name = m.airline_name and e.geo_summary = m.geo_summary
where m.activity_month is null
   or coalesce(m.is_matched_month, -1) <> e.matched
   or coalesce(m.deplaned_passengers, -1) != coalesce(e.deplaned, -1)
   or coalesce(m.enplaned_passengers, -1) != coalesce(e.enplaned, -1)
   or coalesce(m.transit_passengers, -1) != coalesce(e.transit, -1)
   or coalesce(m.landings, -1) != coalesce(e.landings, -1)
   or coalesce(m.passenger_landings, -1) != coalesce(e.passenger_landings, -1)
   or coalesce(m.landed_weight_lb, -1) != coalesce(e.landed_weight_lb, -1)
   or e.has_ratio != case when m.deplaned_per_passenger_landing is not null then 1 else 0 end
   or abs(m.deplaned_per_passenger_landing * e.passenger_landings - e.deplaned) > 0.001
union all
select m.activity_month, m.airline_name, m.geo_summary
from {{ ref('legacy_mart_sfo_airline_month') }} m
left join expected e
    on e.activity_month = m.activity_month and e.airline_name = m.airline_name and e.geo_summary = m.geo_summary
where e.activity_month is null
