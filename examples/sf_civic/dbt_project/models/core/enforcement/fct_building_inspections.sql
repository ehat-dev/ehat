{{ config(materialized='incremental', unique_key='inspection_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- DBI building inspections, one row per scheduled inspection line.
select
    inspection_id,
    appointment_date,
    weather_date,
    scheduled_date,
    request_date,
    reference_number_type,
    permit_number,
    complaint_number,
    permit_record_id,
    linked_complaint_number,
    inspection_code,
    inspection_description,
    result,
    am_pm,
    is_site_visit,
    is_passed,
    is_failed,
    parcel_number,
    zip_code,
    latitude,
    longitude,
    geo_id,
    tenant_id,
    'DBI' as department_code
from {{ ref('int_building_inspections') }}
