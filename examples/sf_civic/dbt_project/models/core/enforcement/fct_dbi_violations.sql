{{ config(materialized='incremental', unique_key='violation_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- Notice of violation line items.
select
    violation_id,
    complaint_number,
    item_sequence_number,
    complaint_filed_date,
    notice_date,
    violation_status,
    receiving_division,
    notice_category,
    is_work_without_permit,
    is_work_beyond_permit,
    is_expired_permit,
    is_cancelled_permit,
    is_unsafe_building,
    parcel_number,
    geo_id,
    tenant_id,
    'DBI' as department_code
from {{ ref('int_dbi_violations') }}
