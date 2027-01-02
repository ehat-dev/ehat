-- In a build with sf_civic_as_of no DBI fact may show something that became known later. Without it there is no cut-off,
-- and the test returns nothing.
{% if var('sf_civic_as_of', '') %}
{% set cutoff = to_dt("'" ~ var('sf_civic_as_of') ~ "'") %}
select 'complaint' as fact, complaint_number as row_id
from {{ ref('fct_dbi_complaints') }}
where date_filed > {{ cutoff }}
   or first_notice_date > {{ cutoff }}
   or abated_date > {{ cutoff }}
   or closed_date > {{ cutoff }}
   or complaint_status is not null
   or notice_type is not null
   or (violation_item_count > 0 and first_notice_date is null)
union all
select 'violation' as fact, violation_id as row_id
from {{ ref('fct_dbi_violations') }}
where notice_date is null
   or notice_date > {{ cutoff }}
   or violation_status is not null
union all
select 'funnel' as fact, permit_tenant_id as row_id
from {{ ref('fct_permit_inspection_funnel') }}
where filed_date > {{ cutoff }}
   or first_inspection_date > {{ cutoff }}
   or (has_full_365d_followup = 1 and {{ add_days('filed_date', 365) }} > {{ cutoff }})
{% else %}
select complaint_number as row_id
from {{ ref('fct_dbi_complaints') }}
where 1 = 0
{% endif %}
