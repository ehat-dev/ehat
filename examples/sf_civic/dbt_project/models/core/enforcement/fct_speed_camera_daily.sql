{{ config(materialized='incremental', unique_key='camera_day_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- Speed camera activity per camera direction and day.
select
    camera_day_id,
    enforcement_date,
    site_id,
    camera_location,
    warnings_issued,
    citations_issued,
    total_issued,
    posted_speed_mph,
    avg_issued_speed_mph,
    over_11_15_mph,
    over_16_20_mph,
    over_21_plus_mph,
    is_active_day,
    is_citation_period,
    citation_period_citations,
    citation_period_issued,
    bucketed_count,
    bucketed_over_21_count,
    speed_weight,
    speed_weighted_sum,
    latitude,
    longitude,
    geo_id,
    tenant_id,
    'MTA' as department_code
from {{ ref('int_speed_camera_daily') }}
