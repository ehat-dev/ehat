-- One row per crash. The flag is null when no camera data is loaded or the crash has no known intersection. Otherwise it
-- matches a search for a camera block of the same tenant that starts or ends at the crash intersection.
with loaded as (
    select count(block_cnn) as located_camera_days from {{ ref('int_speed_camera_daily') }}
),
corners as (
    select distinct b.from_intersection_cnn as from_cnn, b.to_intersection_cnn as to_cnn, d.tenant_id as tenant_id
    from {{ ref('int_speed_camera_daily') }} d
    inner join {{ ref('dim_street_blocks') }} b on d.block_cnn = b.block_cnn
),
expected as (
    select c.crash_id as crash_id, count(c.intersection_cnn) as known_places, count(k.tenant_id) as camera_blocks
    from {{ ref('fct_traffic_crashes') }} c
    left join corners k
        on c.tenant_id = k.tenant_id
       and (c.intersection_cnn = k.from_cnn or c.intersection_cnn = k.to_cnn)
    group by c.crash_id
)
select coalesce(e.crash_id, f.crash_id) as crash_id, e.known_places, e.camera_blocks, f.is_at_camera_block
from expected e
full outer join {{ ref('fct_crash_camera_blocks') }} f on e.crash_id = f.crash_id
cross join loaded l
where e.crash_id is null
   or f.crash_id is null
   or coalesce(f.is_at_camera_block, -1)
      <> case when l.located_camera_days = 0 or e.known_places = 0 then -1 when e.camera_blocks > 0 then 1 else 0 end
