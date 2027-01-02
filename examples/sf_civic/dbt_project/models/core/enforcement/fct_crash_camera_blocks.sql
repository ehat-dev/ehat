{{ config(materialized='incremental', unique_key='crash_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- Injury crashes split by whether they happened at an end of a block that has a speed camera in the loaded window. The
-- flag looks at the place only, so crashes from before a camera was switched on carry it too. It is null, not 0, when the
-- crash has no known intersection or no camera data is loaded.
with camera_blocks as (
    select distinct d.block_cnn as block_cnn, d.tenant_id as tenant_id
    from {{ ref('int_speed_camera_daily') }} d
    where d.block_cnn is not null
),
camera_corners as (
    select distinct intersection_cnn, tenant_id
    from (
        select b.from_intersection_cnn as intersection_cnn, s.tenant_id as tenant_id
        from camera_blocks s
        inner join {{ ref('dim_street_blocks') }} b on s.block_cnn = b.block_cnn
        union all
        select b.to_intersection_cnn as intersection_cnn, s.tenant_id as tenant_id
        from camera_blocks s
        inner join {{ ref('dim_street_blocks') }} b on s.block_cnn = b.block_cnn
    ) ends
    where intersection_cnn is not null
),
loaded as (
    select count(*) as camera_blocks from camera_blocks
)

select
    c.crash_id as crash_id,
    c.collision_date as collision_date,
    c.number_injured as number_injured,
    c.number_killed as number_killed,
    case when l.camera_blocks = 0 or c.intersection_cnn is null then null
         when k.intersection_cnn is not null then 1
         else 0 end as is_at_camera_block,
    c.geo_id as geo_id,
    c.tenant_id as tenant_id
from {{ ref('int_traffic_crashes') }} c
cross join loaded l
left join camera_corners k
    on c.intersection_cnn = k.intersection_cnn
   and c.tenant_id = k.tenant_id
