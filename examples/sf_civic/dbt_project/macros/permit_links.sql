{# The permit source has one record per permit and address, so a permit number can stand for several records. Emits the CTE
   `permit_links`: at most one row per permit number, tenant and parcel_key ('' when the row names no parcel), holding the
   only record of that tenant with the number whose parcel does not contradict the row's. Several such records leave no
   link. Staging normalizes both sides with parcel_normalize before grouping.
   Other tenants' records are never consulted, so a missing link says nothing about them. #}
{% macro permit_links(src, permit_number, parcel_number) -%}
permit_links as (
    select
        k.permit_number as permit_number,
        k.tenant_id as tenant_id,
        k.parcel_key as parcel_key,
        min(p.permit_record_id) as permit_record_id
    from (
        select distinct
            {{ permit_number }} as permit_number,
            tenant_id,
            coalesce({{ parcel_number }}, '') as parcel_key
        from {{ src }}
        where {{ permit_number }} is not null
    ) k
    inner join {{ ref('int_building_permits') }} p
        on k.permit_number = p.permit_number
       and k.tenant_id = p.tenant_id
    where k.parcel_key = ''
       or p.parcel_number is null
       or k.parcel_key = p.parcel_number
    group by k.permit_number, k.tenant_id, k.parcel_key
    having count(*) = 1
)
{%- endmacro %}

{# Rows of `model` whose permit_record_id is not the one a recount per row gives. #}
{% macro permit_link_errors(model, row_id, permit_number, parcel_number=none) -%}
with candidates as (
    select f.{{ row_id }} as row_id, p.permit_record_id as candidate_id
    from {{ ref(model) }} f
    inner join {{ ref('int_building_permits') }} p
        on f.{{ permit_number }} = p.permit_number
       and f.tenant_id = p.tenant_id
    {%- if parcel_number %}
    where f.{{ parcel_number }} is null
       or p.parcel_number is null
       or f.{{ parcel_number }} = p.parcel_number
    {%- endif %}
),
expected as (
    select row_id, min(candidate_id) as expected_id
    from candidates
    group by row_id
    having count(*) = 1
)
select f.{{ row_id }} as row_id, f.permit_record_id as permit_record_id, e.expected_id as expected_id
from {{ ref(model) }} f
left join expected e on f.{{ row_id }} = e.row_id
where coalesce(f.permit_record_id, '') <> coalesce(e.expected_id, '')
{%- endmacro %}
