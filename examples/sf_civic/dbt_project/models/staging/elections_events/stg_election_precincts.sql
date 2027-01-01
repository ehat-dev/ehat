{{ config(materialized='view') }}

select
    {{ norm_str('prec_2022') }} as election_precinct_id,
    {{ to_int('supe22') }} as supervisor_district_num,
    {{ norm_neighborhood('neigh22') }} as neighborhood_name,
    {{ norm_str('neigh22') }} as published_neighborhood_name,
    {{ norm_str('histnhood') }} as historic_neighborhood_name,
    {{ to_int('assemb22') }} as assembly_district_num,
    {{ to_int('cong22') }} as congressional_district_num,
    {{ to_int('bart22') }} as bart_district_num,
    {{ to_int('sen22') }} as state_senate_district_num,
    {{ to_int('boe22') }} as board_of_equalization_district_num
from {{ source('sf_civic_raw', 'raw_election_precincts') }}
where {{ norm_str('prec_2022') }} is not null
