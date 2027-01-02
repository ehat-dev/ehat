-- Fails if a fact whose `weather_day` entity is its own date has a day without weather before the weather data ends.
-- Later days are allowed because NOAA publishes late. An empty weather table (light suites) has no last day, so nothing fails.
{%- set fact_days = {
    'fct_bart_od_hourly': 'exit_date',
    'fct_speed_camera_daily': 'enforcement_date',
    'fct_street_use_permits': 'permit_start_date',
} %}
with fact_days as (
    {%- for fact, day in fact_days.items() %}
    select distinct '{{ fact }}' as fact_name, {{ day }} as fact_day from {{ ref(fact) }}
    {%- if not loop.last %}
    union all
    {%- endif %}
    {%- endfor %}
),
bounds as (
    select max(weather_date) as last_day from {{ ref('dim_weather_daily') }}
)

select f.fact_name, f.fact_day
from fact_days f
cross join bounds b
left join {{ ref('dim_weather_daily') }} w
    on f.fact_day = w.weather_date
where w.weather_date is null
  and f.fact_day <= b.last_day
