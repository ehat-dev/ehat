-- Exemptions are published only for groups of five or more parcels, and grouping must not change a roll and tenant total.
-- No row-level or mart column may show an exemption, its code or the net value, since each one shows who claims it.
with truth as (
    select
        closed_roll_year,
        tenant_id,
        count(*) as parcels,
        sum(has_homeowner_exemption) as homeowner_parcels,
        sum(exemption_total_usd) as exemptions_usd,
        sum(net_assessed_usd) as net_usd
    from {{ ref('int_property_tax_rolls') }}
    group by closed_roll_year, tenant_id
),
published as (
    select
        closed_roll_year,
        tenant_id,
        min(parcel_count) as smallest_group,
        sum(parcel_count) as parcels,
        sum(homeowner_exemption_parcels) as homeowner_parcels,
        sum(exemption_total_usd) as exemptions_usd,
        sum(net_assessed_usd) as net_usd
    from {{ ref('fct_property_exemptions') }}
    group by closed_roll_year, tenant_id
)

select concat({{ to_str('t.closed_roll_year') }}, ' ', t.tenant_id) as problem
from truth t
left join published p
    on t.closed_roll_year = p.closed_roll_year
   and t.tenant_id = p.tenant_id
where (t.parcels < 5 and p.parcels is not null)
   or (t.parcels >= 5 and (
        p.parcels is null
        or p.smallest_group < 5
        or p.parcels <> t.parcels
        or p.homeowner_parcels <> t.homeowner_parcels
        or p.exemptions_usd <> t.exemptions_usd
        or p.net_usd <> t.net_usd))
{%- for relation in [ref('fct_property_tax_rolls'), ref('fct_parcel_roll_years'), ref('legacy_mart_assessment_roll_neighborhood')] %}
{%- for column in (adapter.get_columns_in_relation(relation) if execute else []) if 'exemption' in column.name or 'net_assessed' in column.name %}
union all
select '{{ relation.identifier }}.{{ column.name }}' as problem
{%- endfor %}
{%- endfor %}
