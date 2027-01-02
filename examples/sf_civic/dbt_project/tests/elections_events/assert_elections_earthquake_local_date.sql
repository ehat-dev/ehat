-- Recomputes the San Francisco date from the raw UTC text without the engines' time zone functions, and requires every
-- raw event to be compared. Daylight saving time runs from the second Sunday of March, 10:00 UTC, to the first Sunday
-- of November, 09:00 UTC. The years are those of dim_time_spine; an event outside them fails.
{%- set first_year = var('sf_civic_spine_start')[:4] | int %}
{%- set last_year = var('sf_civic_spine_end')[:4] | int %}
with raw_events as (
    select
        {{ norm_str('id') }} as seismic_event_id,
        event_time as event_time,
        {{ to_dt('event_time') }} as utc_date,
        {{ to_int("substring(event_time, 12, 2)") }} as utc_hour,
        case
            {%- for year in range(first_year, last_year + 1) %}
            {%- set march_8 = modules.datetime.date(year, 3, 8) %}
            {%- set november_1 = modules.datetime.date(year, 11, 1) %}
            {%- set dst_start = march_8 + modules.datetime.timedelta(days=6 - march_8.weekday()) %}
            {%- set dst_end = november_1 + modules.datetime.timedelta(days=6 - november_1.weekday()) %}
            when event_time >= '{{ dst_start }}T10' and event_time < '{{ dst_end }}T09' then 7
            {%- endfor %}
            when event_time >= '{{ first_year }}-01-01T08' and event_time < '{{ last_year + 1 }}-01-01T08' then 8
        end as hours_behind_utc
    from {{ source('sf_civic_raw', 'raw_earthquakes') }}
),
expected as (
    select
        seismic_event_id,
        event_time,
        case
            when hours_behind_utc is null then null
            when utc_hour < hours_behind_utc then {{ add_days('utc_date', -1) }}
            else utc_date
        end as local_date
    from raw_events
)
select r.event_time as raw_event_time, r.local_date as expected_date, e.event_date as actual_date
from expected r
left join {{ ref('fct_earthquakes') }} e
    on r.seismic_event_id = e.seismic_event_id
where r.local_date is null
   or (e.event_date is null and ({{ sf_civic_as_of_cutoff() }} is null or r.local_date <= {{ sf_civic_as_of_cutoff() }}))
   or e.event_date <> r.local_date
