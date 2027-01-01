{{ config(materialized='incremental', unique_key='permit_segment_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

select
    permit_segment_id,
    permit_number,
    permit_type,
    permit_category,
    permit_status,
    is_dropped,
    is_approved,
    approved_date,
    permit_start_date,
    permit_end_date,
    case when permit_end_date >= permit_start_date then {{ days_between('permit_start_date', 'permit_end_date') }} + 1 end as duration_days,
    {{ bool_flag("coalesce(permit_end_date < permit_start_date, false)") }} as is_end_before_start,
    is_end_date_after_as_of,
    location_type,
    {{ geo_surrogate_id('block_cnn', 'neighborhood_id', 'precinct_id', 'supervisor_district_num') }} as geo_id,
    tenant_id,
    zip_code,
    latitude,
    longitude,
    'DPW' as department_code
from {{ ref('int_street_use_permits') }}
