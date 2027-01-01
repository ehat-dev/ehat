{{ config(materialized='view') }}

-- No row is filtered here, so a value that does not parse fails a not_null test instead of lowering a vote total.
select
    {{ norm_str('result_id') }} as result_id,
    {{ to_dt('election_date') }} as election_date,
    {{ to_dt('certified_date') }} as certified_date,
    lower({{ norm_str('district_type') }}) as district_type,
    {{ to_int('district_number') }} as district_num,
    {{ to_int('district_vintage') }} as district_vintage,
    upper({{ norm_str('contest_code') }}) as contest_code,
    upper({{ norm_str('choice_code') }}) as choice_code,
    {{ to_int('votes') }} as votes,
    {{ norm_str('source_file') }} as source_file
from {{ source('sf_civic_raw', 'raw_ca_election_results') }}
