{{ config(materialized='view') }}

select
    {{ norm_str('eviction_id') }} as eviction_id,
    {{ to_dt('file_date') }} as file_date,
    {{ norm_upper('address') }} as normalized_address,
    {{ norm_str('zip') }} as zip_code,
    {{ norm_neighborhood('neighborhood') }} as neighborhood_name,
    nullif({{ to_int('supervisor_district') }}, 0) as supervisor_district_num,
    {{ to_bool_flag('non_payment') }} as is_non_payment,
    {{ to_bool_flag('breach') }} as is_breach,
    {{ to_bool_flag('nuisance') }} as is_nuisance,
    {{ to_bool_flag('owner_move_in') }} as is_owner_move_in,
    {{ to_bool_flag('ellis_act_withdrawal') }} as is_ellis_act,
    {{ to_bool_flag('capital_improvement') }} as is_capital_improvement,
    {{ to_dbl('latitude') }} as latitude,
    {{ to_dbl('longitude') }} as longitude
from {{ source('sf_civic_raw', 'raw_evictions') }}
where {{ norm_str('eviction_id') }} is not null
  and {{ to_dt('file_date') }} is not null
