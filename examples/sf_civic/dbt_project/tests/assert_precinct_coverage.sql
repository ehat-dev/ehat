-- With precincts loaded, an empty or misplaced lookup must not pass as "outside the map". Precincts nest in supervisor
-- districts, so the assigned precinct's district is an independent check on the geometry.
with shares as (
    select
        'blocks on the map' as check_name,
        0.98 as min_share,
        count(case when b.election_precinct_id is not null or a.assignment_method like '%_ambiguous' then 1 end) as good_rows,
        count(*) as all_rows
    from {{ ref('dim_street_blocks') }} b
    left join {{ source('sf_civic_raw', '_sf_civic_precinct_assignments') }} a
        on a.point_kind = 'block' and a.point_key = {{ to_str('b.block_cnn') }}
    cross join (select count(*) as precincts from {{ ref('dim_election_precincts') }}) p
    where p.precincts > 0
    union all
    -- About one block in five lies between precincts in the same district.
    select
        'blocks with a unique precinct' as check_name,
        0.75 as min_share,
        count(b.election_precinct_id) as good_rows,
        count(*) as all_rows
    from {{ ref('dim_street_blocks') }} b
    cross join (select count(*) as precincts from {{ ref('dim_election_precincts') }}) p
    where p.precincts > 0
    union all
    select
        'block and precinct in the same supervisor district' as check_name,
        0.99 as min_share,
        count(case when b.supervisor_district_num = p.supervisor_district_num then 1 end) as good_rows,
        count(*) as all_rows
    from {{ ref('dim_street_blocks') }} b
    inner join {{ ref('dim_election_precincts') }} p
        on b.election_precinct_id = p.election_precinct_id
    where b.supervisor_district_num is not null
    union all
    select
        'precincts with a block' as check_name,
        0.98 as min_share,
        count(b.election_precinct_id) as good_rows,
        count(*) as all_rows
    from {{ ref('dim_election_precincts') }} p
    left join (
        select distinct election_precinct_id
        from {{ ref('dim_street_blocks') }}
        where election_precinct_id is not null
    ) b
        on p.election_precinct_id = b.election_precinct_id
)
select check_name, min_share, good_rows, all_rows
from shares
where good_rows < min_share * all_rows
