-- Each precinct link must reach a 2022 district of the matching type and number, and must not be lost.
with links as (
    select election_precinct_id, 'assembly' as district_type, assembly_district_num as district_num, assembly_district_id as sov_district_id
    from {{ ref('dim_election_precincts') }}
    union all
    select election_precinct_id, 'congressional' as district_type, congressional_district_num as district_num, congressional_district_id as sov_district_id
    from {{ ref('dim_election_precincts') }}
    union all
    select election_precinct_id, 'state_senate' as district_type, state_senate_district_num as district_num, state_senate_district_id as sov_district_id
    from {{ ref('dim_election_precincts') }}
    union all
    select election_precinct_id, 'board_of_equalization' as district_type, board_of_equalization_district_num as district_num, board_of_equalization_district_id as sov_district_id
    from {{ ref('dim_election_precincts') }}
),

checked as (
    select
        l.election_precinct_id as election_precinct_id,
        l.sov_district_id as sov_district_id,
        case
            when l.district_num is null then case when l.sov_district_id is null then 1 else 0 end
            when d.district_type = l.district_type and d.district_num = l.district_num and d.district_vintage = 2022 then 1
            else 0
        end as is_valid
    from links l
    left join {{ ref('dim_sov_districts') }} d
        on l.sov_district_id = d.sov_district_id
)

select election_precinct_id, sov_district_id
from checked
where is_valid = 0
