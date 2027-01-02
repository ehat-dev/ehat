{{ config(materialized='table') }}

select
    p.election_precinct_id as election_precinct_id,
    p.supervisor_district_num as supervisor_district_num,
    n.neighborhood_id as neighborhood_id,
    n.neighborhood_name as neighborhood_name,
    p.historic_neighborhood_name as historic_neighborhood_name,
    p.assembly_district_num as assembly_district_num,
    p.congressional_district_num as congressional_district_num,
    p.bart_district_num as bart_district_num,
    p.state_senate_district_num as state_senate_district_num,
    p.board_of_equalization_district_num as board_of_equalization_district_num
from {{ ref('stg_election_precincts') }} p
left join {{ ref('dim_neighborhoods') }} n
    on p.neighborhood_name = n.neighborhood_name
