-- A tenant owns exactly one residue class and starts at its public offset even on a sparse load.
with tenants as (
    select tenant_id, row_number() over (order by tenant_id) as slot, count(*) over () as stride
    from {{ ref('dim_tenants') }}
),
expected as (
    select tenant_id, count(distinct parcel_number) as parcels, count(*) as line_count
    from {{ ref('int_property_tax_rolls') }}
    group by tenant_id
),
observed as (
    select
        r.tenant_id as tenant_id, count(distinct r.parcel_key) as parcels, count(*) as line_count,
        min(r.parcel_key) as first_key, max(r.parcel_key) as last_key,
        max(case when (r.parcel_key - 1) % t.stride + 1 <> t.slot then 1 else 0 end) as outside_slot
    from {{ ref('fct_parcel_roll_years') }} r
    join tenants t on r.tenant_id = t.tenant_id
    group by r.tenant_id
)
select e.tenant_id
from expected e
join tenants t on e.tenant_id = t.tenant_id
left join observed o on e.tenant_id = o.tenant_id
where o.tenant_id is null or o.outside_slot <> 0 or e.line_count <> o.line_count or e.parcels <> o.parcels
   or o.first_key <> t.slot or o.last_key <> (e.parcels - 1) * t.stride + t.slot
