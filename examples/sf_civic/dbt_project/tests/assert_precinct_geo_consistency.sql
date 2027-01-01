-- Blocks carry exactly their assignment. Hierarchy rows carry their block's precinct, and none without a block.
select
    'dim_street_blocks' as model_name,
    count(*) as bad_rows
from {{ ref('dim_street_blocks') }} b
left join (
    select point_key, election_precinct_id
    from {{ source('sf_civic_raw', '_sf_civic_precinct_assignments') }}
    where point_kind = 'block'
) a
    on {{ to_str('b.block_cnn') }} = a.point_key
where coalesce(b.election_precinct_id, '') != coalesce(a.election_precinct_id, '')
having count(*) > 0
union all
select
    'dim_geo_hierarchy' as model_name,
    count(*) as bad_rows
from {{ ref('dim_geo_hierarchy') }} g
left join {{ ref('dim_street_blocks') }} b
    on g.block_cnn = b.block_cnn
where coalesce(g.election_precinct_id, '') != coalesce(b.election_precinct_id, '')
   or (g.block_cnn is null and g.election_precinct_id is not null)
having count(*) > 0
