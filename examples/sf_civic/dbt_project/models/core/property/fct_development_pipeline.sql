{{ config(materialized='incremental', unique_key='project_key') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

select
    project_key,
    case_no,
    permit_number,
    permit_record_id,
    parcel_number,
    pipeline_status,
    status_order,
    snapshot_date,
    status_date,
    planning_approved_date,
    has_approved_entitlement,
    net_pipeline_units,
    new_pipeline_units,
    proposed_units,
    completed_new_units,
    affordable_units,
    is_adu,
    is_state_density_bonus,
    has_development_agreement,
    is_master_project,
    non_residential_net_sqft,
    zoning_district,
    geo_id,
    tenant_id,
    latitude,
    longitude,
    'CPC' as department_code
from {{ ref('int_development_pipeline') }}
