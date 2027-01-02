-- The same parcel can arrive from different publishers with a separator or lower-case suffix.
with samples as (
    select ' 1234a-056 ' as supplied, '1234A056' as expected
    union all select '1234056A', '1234056A'
    union all select '1234-056b', '1234056B'
    union all select '0000-056', ''
    union all select '1234-56', ''
    union all select '1234-056,057', ''
)
select supplied
from samples
where coalesce({{ parcel_normalize('supplied') }}, '') <> expected
{% for name in ['fct_dbi_complaints', 'fct_building_inspections', 'fct_dbi_violations', 'fct_permit_inspection_funnel', 'fct_building_permits'] %}
union all
select parcel_number from {{ ref(name) }}
where parcel_number is not null and coalesce({{ parcel_normalize('parcel_number') }}, '') <> parcel_number
{% endfor %}
