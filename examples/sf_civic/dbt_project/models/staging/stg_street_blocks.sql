{{ config(materialized='view') }}

select
    {{ to_int('cnn') }} as block_cnn,
    {{ norm_upper('streetname') }} as street_name,
    {{ norm_upper('street') }} as street_base,
    {{ norm_upper('st_type') }} as street_type,
    {{ to_int('f_node_cnn') }} as from_intersection_cnn,
    {{ to_int('t_node_cnn') }} as to_intersection_cnn,
    {{ norm_upper('f_st') }} as from_street,
    {{ norm_upper('t_st') }} as to_street,
    {{ norm_str('classcode') }} as street_class_code,
    {{ norm_upper('oneway') }} as oneway_code,
    {{ to_int('lf_fadd') }} as left_from_addr,
    {{ to_int('lf_toadd') }} as left_to_addr,
    {{ to_int('rt_fadd') }} as right_from_addr,
    {{ to_int('rt_toadd') }} as right_to_addr,
    coalesce({{ norm_neighborhood('analysis_neighborhood') }}, {{ norm_neighborhood('nhood') }}) as neighborhood_name,
    nullif({{ to_int('supervisor_district') }}, 0) as supervisor_district_num,
    {{ norm_str('zip_code') }} as zip_code,
    {{ norm_upper('active') }} as active_flag,
    {{ norm_upper('accepted') }} as accepted_flag,
    {{ norm_str('layer') }} as street_layer,
    {{ to_dbl('mid_lat') }} as mid_lat,
    {{ to_dbl('mid_lon') }} as mid_lon,
    {{ to_dbl('from_lat') }} as from_lat,
    {{ to_dbl('from_lon') }} as from_lon,
    {{ to_dbl('to_lat') }} as to_lat,
    {{ to_dbl('to_lon') }} as to_lon
from {{ source('sf_civic_raw', 'raw_street_blocks') }}
where {{ to_int('cnn') }} is not null
