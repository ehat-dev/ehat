{% macro text_part(expr, separator, part) -%}
  {%- if target.type == 'clickhouse' -%}
    {{ norm_str("arrayElement(splitByString('" ~ separator ~ "', coalesce(" ~ to_str(expr) ~ ", '')), " ~ part ~ ")") }}
  {%- else -%}
    {{ norm_str("split_part(coalesce(" ~ to_str(expr) ~ ", ''), '" ~ separator ~ "', " ~ part ~ ")") }}
  {%- endif -%}
{%- endmacro %}

{% macro species_part(expr, part) -%}
  {# Species text is `Latin name :: Common name`; a value without `::` has no common name. #}
  {{ text_part(expr, '::', part) }}
{%- endmacro %}

{# sum() widens to numeric or hugeint on some engines. #}
{% macro environment_cast_int(expr) -%}
  {%- if target.type == 'clickhouse' -%}
    CAST({{ expr }} AS Nullable(Int64))
  {%- else -%}
    cast({{ expr }} as bigint)
  {%- endif -%}
{%- endmacro %}

{# A monthly row is dated the 1st but holds the whole month, so --as-of may show it only once the month has ended. #}
{% macro environment_month_has_ended(month_start) -%}
  {%- if var('sf_civic_as_of', '') -%}
    {{ month_start }} < {{ trunc_month(add_days(to_dt("'" ~ var('sf_civic_as_of') ~ "'"), 1)) }}
  {%- else -%}
    1 = 1
  {%- endif -%}
{%- endmacro %}

{# --as-of leaves snapshots unfiltered. Trees without a planting date stay, because nothing says when they were planted. #}
{% macro environment_tree_is_known(planted_date) -%}
  {%- if var('sf_civic_as_of', '') -%}
    ({{ planted_date }} is null or {{ planted_date }} <= {{ to_dt("'" ~ var('sf_civic_as_of') ~ "'") }})
  {%- else -%}
    1 = 1
  {%- endif -%}
{%- endmacro %}

{% macro row_key(columns) -%}
  {{ md5_hex("concat(" ~ row_key_parts(columns) | join(", '|', ") ~ ")") }}
{%- endmacro %}

{% macro row_key_parts(columns) -%}
  {%- set parts = [] -%}
  {%- for column in columns -%}
    {%- do parts.append("coalesce(" ~ to_str(column) ~ ", '')") -%}
  {%- endfor -%}
  {{ return(parts) }}
{%- endmacro %}
