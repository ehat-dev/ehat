-- The complaint keys used in semantic joins must stay inside the tenant. Inspections are located on their own, so theirs is
-- checked against the complaint's tenant; violations take the tenant of a complaint that must exist.
select 'inspection' as source, i.inspection_id as row_id
from {{ ref('fct_building_inspections') }} i
left join {{ ref('fct_dbi_complaints') }} c on i.complaint_number = c.complaint_number
where coalesce(i.linked_complaint_number, '') <> case when c.tenant_id = i.tenant_id then c.complaint_number else '' end
union all
select 'violation' as source, v.violation_id as row_id
from {{ ref('fct_dbi_violations') }} v
left join {{ ref('fct_dbi_complaints') }} c on v.complaint_number = c.complaint_number
where c.complaint_number is null
   or c.tenant_id <> v.tenant_id
