{% macro property_matches(expr, pattern) -%}
  {%- if target.type == 'clickhouse' -%}
    match({{ expr }}, '{{ pattern }}')
  {%- elif target.type == 'postgres' -%}
    ({{ expr }} ~ '{{ pattern }}')
  {%- else -%}
    regexp_matches({{ expr }}, '{{ pattern }}')
  {%- endif -%}
{%- endmacro %}

{% macro property_is_parcel(expr) -%}
  {{ property_matches(expr, '^[0-9]{4}[A-Z]?[0-9]{3}[A-Z]?$') }}
{%- endmacro %}

{% macro property_parcel_part(expr, width) -%}
  {#- Digits zero-padded to `width` plus an optional letter. Anything else, such as a list of lots, names no single parcel. -#}
  {%- set v = "upper(" ~ norm_str(expr) ~ ")" -%}
  case when {{ property_matches(v, '^[0-9]{1,' ~ width ~ '}[A-Z]?$') }} then
  {% if target.type == 'clickhouse' -%}
    concat(leftPad(extract({{ v }}, '^[0-9]+'), {{ width }}, '0'), extract({{ v }}, '[A-Z]*$'))
  {%- elif target.type == 'postgres' -%}
    lpad(substring({{ v }} from '^[0-9]+'), {{ width }}, '0') || substring({{ v }} from '[A-Z]*$')
  {%- else -%}
    lpad(regexp_extract({{ v }}, '^[0-9]+'), {{ width }}, '0') || regexp_extract({{ v }}, '[A-Z]*$')
  {%- endif %} end
{%- endmacro %}

{% macro property_known_roll(year_expr) -%}
  {#- With --as-of, a roll is known from the July 1 it starts on. The loader compares only the year text. -#}
  {%- set d = var('sf_civic_as_of', '') -%}
  {%- if d -%}
    {{ year_expr }} <= {{ d[:4] | int - (1 if d[5:7] | int < 7 else 0) }}
  {%- else -%}
    1 = 1
  {%- endif -%}
{%- endmacro %}

{% macro property_is_known(date_expr) -%}
  ({{ sf_civic_as_of_cutoff() }} is null or {{ date_expr }} <= {{ sf_civic_as_of_cutoff() }})
{%- endmacro %}

{% macro property_known_date(date_expr) -%}
  case when {{ property_is_known(date_expr) }} then {{ date_expr }} end
{%- endmacro %}

{% macro property_year(expr) -%}
  cast(extract(year from {{ expr }}) as {{ 'bigint' if target.type != 'clickhouse' else 'Nullable(Int64)' }})
{%- endmacro %}

{% macro property_tenant_id(district_tenant, neighborhood_tenant, block_tenant) -%}
  coalesce(
    nullif(nullif({{ district_tenant }}, ''), 'tenant_sf_citywide'),
    nullif(nullif({{ neighborhood_tenant }}, ''), 'tenant_sf_citywide'),
    nullif(nullif({{ block_tenant }}, ''), 'tenant_sf_citywide'),
    'tenant_sf_citywide'
  )
{%- endmacro %}

{% macro property_prior_quarter_end(dt) -%}
  {%- if target.type == 'clickhouse' -%}
    toDate32(addDays(toStartOfQuarter({{ dt }}), -1))
  {%- else -%}
    cast(cast(date_trunc('quarter', {{ dt }}) as date) - interval '1 day' as date)
  {%- endif -%}
{%- endmacro %}
