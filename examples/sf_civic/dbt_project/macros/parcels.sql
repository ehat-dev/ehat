{% macro parcel_normalize(expr) -%}
  {#- Uppercase without hyphens, or null when the value names no single parcel. Digits are never padded or cut: a value
      with a missing zero could belong to several parcels. -#}
  {%- set v = "replace(" ~ norm_upper(expr) ~ ", '-', '')" -%}
  {#- The addressing system reuses block 0000 for unrelated locations. -#}
  case when {{ property_is_parcel(v) }} and {{ v }} not like '0000%' then {{ v }} end
{%- endmacro %}

{% macro parcel_only_value(expr, address_flag) -%}
  {#- The one value all rows of a group agree on. City address rows decide when they carry a value; a disagreement is null. -#}
  {%- set addressed = "case when " ~ address_flag ~ " = 1 then " ~ expr ~ " end" -%}
  case
    when count(distinct {{ addressed }}) = 1 then min({{ addressed }})
    when count(distinct {{ addressed }}) = 0 and count(distinct {{ expr }}) = 1 then min({{ expr }})
  end
{%- endmacro %}
