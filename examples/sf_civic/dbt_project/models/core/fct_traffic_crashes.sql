{{ config(materialized='incremental', unique_key='crash_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- Vision Zero injury traffic crashes normalized to intersection_cnn, surrogate geo_id -> dim_geo_hierarchy,
-- and tenant_id. Exposes updated_ts for incremental entity-mart sync.
select
    crash_id,
    case_id,
    collision_ts,
    updated_ts,
    collision_date,
    weather_date,
    raw_intersection_cnn,
    intersection_cnn,
    geo_id,
    tenant_id,
    collision_severity,
    number_injured,
    number_killed,
    is_fatal_crash,
    involves_pedestrian,
    involves_cyclist,
    collision_type,
    dph_collision_group_desc,
    party1_type,
    party2_type,
    party_at_fault,
    lighting_condition,
    road_surface,
    control_device,
    primary_road,
    secondary_road,
    intersection_label,
    latitude,
    longitude
from {{ ref('int_traffic_crashes') }}
