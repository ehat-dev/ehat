-- Each district type counts a mapped precinct once.
with counted as (
    select district_type, sum(coalesce(precinct_count, 0)) as precinct_count
    from {{ ref('dim_sov_districts') }}
    group by district_type
),

expected as (
    select 'county' as district_type, count(*) as precinct_count from {{ ref('dim_election_precincts') }}
    union all
    select 'assembly' as district_type, count(assembly_district_num) as precinct_count from {{ ref('dim_election_precincts') }}
    union all
    select 'congressional' as district_type, count(congressional_district_num) as precinct_count from {{ ref('dim_election_precincts') }}
    union all
    select 'state_senate' as district_type, count(state_senate_district_num) as precinct_count from {{ ref('dim_election_precincts') }}
    union all
    select 'board_of_equalization' as district_type, count(board_of_equalization_district_num) as precinct_count from {{ ref('dim_election_precincts') }}
    union all
    select 'supervisorial' as district_type, count(supervisor_district_num) as precinct_count from {{ ref('dim_election_precincts') }}
)

select e.district_type as district_type, e.precinct_count as expected_count, c.precinct_count as actual_count
from expected e
left join counted c
    on e.district_type = c.district_type
where coalesce(c.precinct_count, 0) <> e.precinct_count
