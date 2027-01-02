{{ config(materialized='incremental', unique_key='complaint_number') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- DBI complaints, one row per complaint.
select
    complaint_number,
    date_filed,
    weather_date,
    first_notice_date,
    abated_date,
    closed_date,
    end_date,
    complaint_status,
    notice_type,
    receiving_division,
    assigned_division,
    is_open,
    has_violation_notice,
    violation_item_count,
    days_to_end,
    has_90d_followup,
    is_ended_within_90d,
    days_notice_to_abatement,
    parcel_number,
    zip_code,
    latitude,
    longitude,
    geo_id,
    tenant_id,
    'DBI' as department_code
from {{ ref('int_dbi_complaints') }}
