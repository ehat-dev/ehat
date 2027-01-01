{{ config(materialized='table') }}

-- Precincts are counted per district before the join, so this table stays at one row per district.
with precinct_districts as (
    select 'county' as district_type, cast(38 as bigint) as district_num, cast(2022 as bigint) as district_vintage, count(*) as precinct_count
    from {{ ref('int_election_precincts') }}
    having count(*) > 0
    union all
    select 'assembly' as district_type, assembly_district_num as district_num, cast(2022 as bigint) as district_vintage, count(*) as precinct_count
    from {{ ref('int_election_precincts') }}
    where assembly_district_num is not null
    group by assembly_district_num
    union all
    select 'congressional' as district_type, congressional_district_num as district_num, cast(2022 as bigint) as district_vintage, count(*) as precinct_count
    from {{ ref('int_election_precincts') }}
    where congressional_district_num is not null
    group by congressional_district_num
    union all
    select 'state_senate' as district_type, state_senate_district_num as district_num, cast(2022 as bigint) as district_vintage, count(*) as precinct_count
    from {{ ref('int_election_precincts') }}
    where state_senate_district_num is not null
    group by state_senate_district_num
    union all
    select 'board_of_equalization' as district_type, board_of_equalization_district_num as district_num, cast(2022 as bigint) as district_vintage, count(*) as precinct_count
    from {{ ref('int_election_precincts') }}
    where board_of_equalization_district_num is not null
    group by board_of_equalization_district_num
    union all
    select 'supervisorial' as district_type, supervisor_district_num as district_num, cast(2022 as bigint) as district_vintage, count(*) as precinct_count
    from {{ ref('int_election_precincts') }}
    where supervisor_district_num is not null
    group by supervisor_district_num
),

districts as (
    select district_type, district_num, district_vintage
    from {{ ref('int_sov_district_results') }}
    union distinct
    select district_type, district_num, district_vintage
    from precinct_districts
)

select
    d.district_type || '_' || {{ to_str('d.district_vintage') }} || '_' || {{ to_str('d.district_num') }} as sov_district_id,
    d.district_type as district_type,
    d.district_num as district_num,
    d.district_vintage as district_vintage,
    case d.district_type
        when 'county' then 'San Francisco County, SOS code '
        when 'assembly' then 'State Assembly District '
        when 'congressional' then 'Congressional District '
        when 'state_senate' then 'State Senate District '
        when 'board_of_equalization' then 'Board of Equalization District '
        when 'supervisorial' then 'Supervisorial District '
    end || {{ to_str('d.district_num') }} || ' (' || {{ to_str('d.district_vintage') }} || ' map)' as district_label,
    p.precinct_count as precinct_count
from districts d
left join precinct_districts p
    on d.district_type = p.district_type
   and d.district_num = p.district_num
   and d.district_vintage = p.district_vintage
