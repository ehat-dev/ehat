{{ config(materialized='incremental', unique_key='project_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

select
    project_id,
    project_status,
    construction_status,
    construction_stage,
    parcel_number,
    planning_case_number,
    lead_agency,
    housing_program,
    project_type,
    housing_tenure,
    snapshot_date,
    building_permit_issued_date,
    estimated_completion_date,
    total_units,
    affordable_units,
    family_units,
    senior_units,
    homeless_units,
    is_in_development_pipeline,
    has_identical_unit_twin,
    geo_id,
    tenant_id,
    latitude,
    longitude,
    'MYR' as department_code
from {{ ref('int_affordable_housing_pipeline') }}
