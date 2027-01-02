{% macro utc_iso_to_ts(expr) -%}
  {# USGS publishes ISO-8601 UTC (`...T10:39:19.050Z`); `to_ts` would read it as San Francisco wall-clock time. #}
  {%- if target.type == 'clickhouse' -%}
    parseDateTime64BestEffortOrNull(toString({{ expr }}), 3, 'UTC')
  {%- elif target.type == 'postgres' -%}
    (cast(replace(replace(nullif(cast({{ expr }} as text), ''), 'T', ' '), 'Z', '') as timestamp) at time zone 'UTC')
  {%- else -%}
    timezone('UTC', try_cast(replace(replace(cast({{ expr }} as varchar), 'T', ' '), 'Z', '') as timestamp))
  {%- endif -%}
{%- endmacro %}

{% macro sf_local_date(ts_expr) -%}
  {%- if target.type == 'clickhouse' -%}
    toDate32(toTimeZone({{ ts_expr }}, 'America/Los_Angeles'))
  {%- elif target.type == 'postgres' -%}
    cast(({{ ts_expr }}) at time zone 'America/Los_Angeles' as date)
  {%- else -%}
    cast(timezone('America/Los_Angeles', {{ ts_expr }}) as date)
  {%- endif -%}
{%- endmacro %}

{% macro utc_hour(ts_expr) -%}
  {# A plain UTC wall-clock hour: DuckDB and Postgres would cut a zoned timestamp into days in the session's time zone. #}
  {%- if target.type == 'clickhouse' -%}
    toStartOfHour(toTimeZone({{ ts_expr }}, 'UTC'))
  {%- elif target.type == 'postgres' -%}
    date_trunc('hour', ({{ ts_expr }}) at time zone 'UTC')
  {%- else -%}
    date_trunc('hour', timezone('UTC', {{ ts_expr }}))
  {%- endif -%}
{%- endmacro %}

{% macro days_between(start_dt, end_dt) -%}
  {%- if target.type == 'clickhouse' -%}
    dateDiff('day', {{ start_dt }}, {{ end_dt }})
  {%- elif target.type == 'postgres' -%}
    cast(({{ end_dt }}) - ({{ start_dt }}) as bigint)
  {%- else -%}
    date_diff('day', {{ start_dt }}, {{ end_dt }})
  {%- endif -%}
{%- endmacro %}

{% macro comma_int(expr) -%}
  {{ to_int("replace(" ~ norm_str(expr) ~ ", ',', '')") }}
{%- endmacro %}

{% macro sf_civic_as_of_cutoff() -%}
  {# Null without `--as-of`, so that scheduled future dates stay visible on a normal load. #}
  {{ to_dt("'" ~ var('sf_civic_as_of') ~ "'") }}
{%- endmacro %}
