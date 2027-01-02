-- Padded block (4 digits, optional letter) plus lot (3 digits, optional letter); anything else cannot join to the roll.
{%- set tables = ['fct_property_tax_rolls', 'fct_development_pipeline', 'fct_affordable_housing_pipeline', 'fct_housing_production'] %}
{%- for t in tables %}
{%- if not loop.first %}
union all
{%- endif %}
select '{{ t }}' as model, parcel_number
from {{ ref(t) }}
where parcel_number is not null
  and coalesce({{ parcel_normalize('parcel_number') }}, '') <> parcel_number
{%- endfor %}
