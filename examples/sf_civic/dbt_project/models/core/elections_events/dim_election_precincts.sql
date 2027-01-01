{{ config(materialized='table') }}

select
    election_precinct_id,
    supervisor_district_num,
    neighborhood_id,
    neighborhood_name,
    historic_neighborhood_name,
    assembly_district_num,
    congressional_district_num,
    bart_district_num,
    state_senate_district_num,
    board_of_equalization_district_num,
    'assembly_2022_' || {{ to_str('assembly_district_num') }} as assembly_district_id,
    'congressional_2022_' || {{ to_str('congressional_district_num') }} as congressional_district_id,
    'state_senate_2022_' || {{ to_str('state_senate_district_num') }} as state_senate_district_id,
    'board_of_equalization_2022_' || {{ to_str('board_of_equalization_district_num') }} as board_of_equalization_district_id,
    'REG' as department_code
from {{ ref('int_election_precincts') }}
