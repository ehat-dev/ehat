{{ config(materialized='view') }}

select
    {{ to_int('treeid') }} as tree_id,
    {{ norm_str('legalstatus') }} as legal_status,
    {{ norm_str('species') }} as species,
    {{ species_part('species', 1) }} as species_latin_name,
    {{ species_part('species', 2) }} as species_common_name,
    {{ norm_str('siteinfo') }} as site_info,
    {{ norm_str('planter') }} as planter,
    {{ to_dt('planteddate') }} as planted_date,
    {{ to_dbl('mapdbh') }} as diameter_in,
    {{ norm_str('dbhrange') }} as diameter_range_code,
    {{ norm_str('plotsize') }} as plot_size,
    {{ to_dbl('latitude') }} as latitude,
    {{ to_dbl('longitude') }} as longitude,
    nullif({{ to_int('supervisordistrict') }}, 0) as supervisor_district_num,
    {{ norm_neighborhood('analysis_neighborhood') }} as neighborhood_name,
    -- The publisher zero-pads CNN here and not on street blocks, so both sides compare as integers
    nullif({{ to_int('cnn') }}, 0) as block_cnn,
    {{ norm_str('zip_code') }} as zip_code
from {{ source('sf_civic_environment_raw', 'raw_street_trees') }}
where {{ environment_tree_is_known(to_dt('planteddate')) }}
