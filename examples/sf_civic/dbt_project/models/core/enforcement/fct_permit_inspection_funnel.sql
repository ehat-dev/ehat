{{ config(materialized='incremental', unique_key='permit_tenant_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- Building permits in the loaded window and what happened next.
select
    permit_tenant_id,
    permit_number,
    permit_record_id,
    filed_date,
    permit_type_desc,
    parcel_number,
    parcel_count,
    scheduled_visit_count,
    first_inspection_date,
    inspection_count,
    is_inspected,
    days_to_first_inspection,
    has_same_parcel_complaint_365d,
    has_same_parcel_notice_365d,
    has_full_365d_followup,
    geo_id,
    tenant_id,
    'DBI' as department_code
from {{ ref('int_permit_inspection_funnel') }}
