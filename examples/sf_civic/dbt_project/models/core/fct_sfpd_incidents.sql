{{ config(materialized='incremental', unique_key='incident_row_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- SFPD incident reports with multi-date incident_date vs report_date, normalized to
-- intersection_cnn, surrogate geo_id -> dim_geo_hierarchy, and tenant_id.
select
    incident_row_id,
    incident_id,
    incident_number,
    incident_ts,
    incident_date,
    weather_date,
    report_ts,
    report_date,
    report_delay_hours,
    raw_cnn,
    intersection_cnn,
    geo_id,
    tenant_id,
    incident_category,
    incident_subcategory,
    resolution,
    report_type_code,
    is_filed_online,
    intersection_label,
    latitude,
    longitude,
    'POL' as department_code
from {{ ref('int_sfpd_incidents') }}
