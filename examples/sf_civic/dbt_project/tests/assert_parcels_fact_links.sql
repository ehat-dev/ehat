-- Every fact row that names one parcel meets exactly one parcel of its own tenant, using the key expression of the semantic
-- models. A missing parcel drops the row from parcel breakdowns; a second one counts it twice.
{%- set tables = [
    'dim_addresses', 'fct_property_tax_rolls', 'fct_development_pipeline', 'fct_affordable_housing_pipeline',
    'fct_housing_production', 'fct_building_permits', 'fct_building_inspections', 'fct_dbi_complaints',
    'fct_dbi_violations', 'fct_permit_inspection_funnel'
] %}
with links as (
{%- for t in tables %}
{%- if not loop.first %}
    union all
{%- endif %}
    select
        '{{ t }}' as source_model,
        x.fact_rows as fact_rows,
        x.joined_rows as joined_rows,
        x.linked_rows as linked_rows,
        x.same_tenant_rows as same_tenant_rows
    from (
        select
            max(n.fact_rows) as fact_rows,
            count(*) as joined_rows,
            count(d.parcel_join_key) as linked_rows,
            count(case when d.tenant_id = f.tenant_id then 1 end) as same_tenant_rows
        from {{ ref(t) }} f
        cross join (
            select count(*) as fact_rows
            from {{ ref(t) }} c
            where {{ parcel_normalize('c.parcel_number') }} is not null
        ) n
        left join {{ ref('dim_parcels') }} d
            on f.tenant_id || '|' || upper(replace(f.parcel_number, '-', '')) = d.parcel_join_key
        where {{ parcel_normalize('f.parcel_number') }} is not null
    ) x
{%- endfor %}
)

select *
from links
where joined_rows <> fact_rows
   or linked_rows <> fact_rows
   or same_tenant_rows <> fact_rows
