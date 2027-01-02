{% macro bart_iso_weekday(dt_expr) -%}
  {%- if target.type == 'clickhouse' -%}
    toInt64(toDayOfWeek({{ dt_expr }}))
  {%- else -%}
    cast(extract(isodow from {{ dt_expr }}) as bigint)
  {%- endif -%}
{%- endmacro %}

{% macro bart_local_hour(ts_expr) -%}
  {%- if target.type == 'clickhouse' -%}
    toHour(toTimeZone({{ ts_expr }}, 'America/Los_Angeles'))
  {%- else -%}
    extract(hour from timezone('America/Los_Angeles', {{ ts_expr }}))
  {%- endif -%}
{%- endmacro %}

{# The San Francisco wall-clock hour as a UTC instant, the form dim_time_spine_hourly joins on #}
{% macro bart_hour_ts(dt_expr, hour_expr) -%}
  {{ to_ts("concat(" ~ to_str(dt_expr) ~ ", ' ', case when " ~ hour_expr ~ " < 10 then '0' else '' end, " ~ to_str(hour_expr) ~ ", ':00:00')") }}
{%- endmacro %}

{% macro bart_day_type(service_date_expr) -%}
  case {{ bart_iso_weekday(service_date_expr) }} when 6 then 'saturday' when 7 then 'sunday' else 'weekday' end
{%- endmacro %}

{# Peaks are Monday-Friday exit hours; holidays are not modelled #}
{% macro bart_time_period(service_date_expr, hour_expr) -%}
  case
    when {{ bart_iso_weekday(service_date_expr) }} <= 5 and {{ hour_expr }} between 7 and 9 then 'am_peak'
    when {{ bart_iso_weekday(service_date_expr) }} <= 5 and {{ hour_expr }} between 16 and 18 then 'pm_peak'
    else 'off_peak'
  end
{%- endmacro %}

{# The preset whose pair rule chose the loaded rows. A custom window records only its dates, so scripts/build.py passes the
   preset it was built from; without it the rule is unknown and assert_bart_preset_pair_rule fails. #}
{% macro bart_base_preset(preset_expr) -%}
  case when {{ preset_expr }} like 'custom%' then '{{ var('sf_civic_base_preset', '') }}' else {{ preset_expr }} end
{%- endmacro %}
