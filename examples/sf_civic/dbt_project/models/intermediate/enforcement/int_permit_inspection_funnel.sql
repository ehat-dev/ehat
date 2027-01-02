{{ config(materialized='incremental', unique_key='permit_tenant_id') }}

-- One row per permit number and tenant, for permits filed in the loaded window. permit_number repeats in the permit
-- source, sometimes with another parcel, so permits are deduplicated before any join and complaints are matched on every parcel.
-- Joins stay inside the tenant: a row must not reveal another tenant's activity. Complaints carry no permit number, so
-- those steps mean "same parcel", not causation. An inspection counts once it has a result; a line without one may be
-- an appointment that never took place.
with permit_rows as (
    select
        p.permit_record_id as permit_record_id,
        count(*) over (partition by p.permit_number, p.tenant_id) as record_count,
        p.permit_number as permit_number,
        p.filed_date as filed_date,
        p.permit_type_desc as permit_type_desc,
        p.parcel_number as parcel_number,
        p.block_cnn as block_cnn,
        p.neighborhood_id as neighborhood_id,
        p.precinct_id as precinct_id,
        p.supervisor_district_num as supervisor_district_num,
        p.tenant_id as tenant_id,
        row_number() over (partition by p.permit_number, p.tenant_id order by p.filed_date, p.permit_record_id) as rn
    from {{ ref('int_building_permits') }} p
    where p.permit_number is not null
),
permits as (
    select * from permit_rows where rn = 1
),
parcels as (
    select distinct permit_number, tenant_id, parcel_number
    from permit_rows
    where parcel_number is not null
),
parcel_counts as (
    select
        permit_number,
        tenant_id,
        count(distinct parcel_number) as parcel_count,
        -- No single parcel represents a multi-lot permit or one with an unidentified lot.
        case when count(parcel_number) = count(*) and min(parcel_number) = max(parcel_number)
             then min(parcel_number) end as only_parcel_number
    from permit_rows
    group by permit_number, tenant_id
),
inspected as (
    select
        p.permit_number as permit_number,
        p.tenant_id as tenant_id,
        count(*) as scheduled_visit_count,
        count(case when i.is_passed + i.is_failed > 0 then 1 end) as inspection_count,
        min(case when i.is_passed + i.is_failed > 0 then i.appointment_date end) as first_inspection_date
    from permits p
    inner join {{ ref('int_building_inspections') }} i
        on p.permit_number = i.permit_number
       and p.tenant_id = i.tenant_id
    where i.is_site_visit = 1
      and i.appointment_date >= p.filed_date
    group by p.permit_number, p.tenant_id
),
parcel_complaints as (
    select
        p.permit_number as permit_number,
        p.tenant_id as tenant_id,
        count(*) as complaint_count,
        count(case when c.first_notice_date >= p.filed_date
                    and c.first_notice_date <= {{ add_days('p.filed_date', 365) }} then 1 end) as noticed_count
    from permits p
    inner join parcels l
        on p.permit_number = l.permit_number
       and p.tenant_id = l.tenant_id
    inner join {{ ref('int_dbi_complaints') }} c
        on l.parcel_number = c.parcel_number
       and l.tenant_id = c.tenant_id
    where c.date_filed >= p.filed_date
      and c.date_filed <= {{ add_days('p.filed_date', 365) }}
    group by p.permit_number, p.tenant_id
)

select
    concat(p.permit_number, '|', p.tenant_id) as permit_tenant_id,
    p.permit_number as permit_number,
    case when p.record_count = 1 then p.permit_record_id end as permit_record_id,
    p.filed_date as filed_date,
    p.permit_type_desc as permit_type_desc,
    n.only_parcel_number as parcel_number,
    coalesce(n.parcel_count, 0) as parcel_count,
    coalesce(i.scheduled_visit_count, 0) as scheduled_visit_count,
    i.first_inspection_date as first_inspection_date,
    coalesce(i.inspection_count, 0) as inspection_count,
    {{ bool_flag('coalesce(i.inspection_count, 0) > 0') }} as is_inspected,
    case when i.first_inspection_date is not null
         then {{ enforcement_days_between('p.filed_date', 'i.first_inspection_date') }} end as days_to_first_inspection,
    {{ bool_flag('coalesce(c.complaint_count, 0) > 0') }} as has_same_parcel_complaint_365d,
    {{ bool_flag('coalesce(c.noticed_count, 0) > 0') }} as has_same_parcel_notice_365d,
    {{ bool_flag("n.parcel_count > 0 and " ~ add_days('p.filed_date', 365) ~ " <= " ~ sf_civic_backlog_window_end()) }} as has_full_365d_followup,
    p.block_cnn as block_cnn,
    p.neighborhood_id as neighborhood_id,
    p.precinct_id as precinct_id,
    p.supervisor_district_num as supervisor_district_num,
    {{ geo_surrogate_id('p.block_cnn', 'p.neighborhood_id', 'p.precinct_id', 'p.supervisor_district_num') }} as geo_id,
    p.tenant_id as tenant_id
from permits p
left join parcel_counts n
    on p.permit_number = n.permit_number
   and p.tenant_id = n.tenant_id
left join inspected i
    on p.permit_number = i.permit_number
   and p.tenant_id = i.tenant_id
left join parcel_complaints c
    on p.permit_number = c.permit_number
   and p.tenant_id = c.tenant_id
