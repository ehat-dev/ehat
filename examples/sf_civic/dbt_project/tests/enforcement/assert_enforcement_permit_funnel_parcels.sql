-- Check every filing directly. A single parcel link requires agreement across all records.
-- A complaint on any known parcel still counts, including one on a multi-parcel permit.
with filings as (
    select
        f.permit_tenant_id as permit_tenant_id,
        f.filed_date as filed_date,
        f.tenant_id as tenant_id,
        {{ parcel_normalize('p.parcel_number') }} as parcel_number
    from {{ ref('fct_permit_inspection_funnel') }} f
    inner join {{ ref('int_building_permits') }} p
        on f.permit_number = p.permit_number and f.tenant_id = p.tenant_id
),
expected as (
    select
        p.permit_tenant_id as permit_tenant_id,
        count(distinct p.parcel_number) as parcel_count,
        count(*) - count(p.parcel_number) as missing_lots,
        min(p.parcel_number) as first_lot,
        count(case when c.date_filed >= p.filed_date and c.date_filed <= {{ add_days('p.filed_date', 365) }}
                   then 1 end) as complaints
    from filings p
    left join {{ ref('fct_dbi_complaints') }} c
        on p.parcel_number = c.parcel_number and p.tenant_id = c.tenant_id
    group by p.permit_tenant_id
)
select f.permit_tenant_id
from {{ ref('fct_permit_inspection_funnel') }} f
left join expected e on f.permit_tenant_id = e.permit_tenant_id
where e.permit_tenant_id is null
   or f.parcel_count <> e.parcel_count
   or coalesce(f.parcel_number, '') <> case when e.parcel_count = 1 and e.missing_lots = 0 then e.first_lot else '' end
   or (f.has_same_parcel_complaint_365d = 1) <> (e.complaints > 0)
