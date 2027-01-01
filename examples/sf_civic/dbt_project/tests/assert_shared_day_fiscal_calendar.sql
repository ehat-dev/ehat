-- Fails if a fact's business day (its `fiscal_day` entity) is missing or outside the fiscal calendar: those rows would
-- fall into an unnamed fiscal year.
{%- set fact_days = {
    'fct_traffic_crashes': 'collision_date',
    'fct_sfpd_incidents': 'incident_date',
    'fct_311_cases': 'opened_date',
    'fct_311_open_backlog': 'snapshot_date',
    'fct_fire_ems_calls': 'call_date',
    'fct_parking_transactions': 'session_date',
    'fct_building_permits': 'filed_date',
    'fct_evictions': 'file_date',
    'fct_bike_trips': 'trip_date',
} %}
with fact_days as (
    {%- for fact, day in fact_days.items() %}
    select distinct '{{ fact }}' as fact_name, {{ day }} as fact_day from {{ ref(fact) }}
    {%- if not loop.last %}
    union all
    {%- endif %}
    {%- endfor %}
)

select f.fact_name, f.fact_day
from fact_days f
left join {{ ref('dim_time_spine') }} s
    on f.fact_day = s.date_day
where s.date_day is null
