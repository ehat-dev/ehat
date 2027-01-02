{{ config(materialized='incremental', unique_key='result_id') }}

select
    result_id,
    election_date,
    certified_date,
    district_type,
    district_num,
    district_vintage,
    -- The map year is part of the key: 2026 congressional districts reuse the 2022 numbers with other boundaries.
    district_type || '_' || {{ to_str('district_vintage') }} || '_' || {{ to_str('district_num') }} as sov_district_id,
    contest_code,
    choice_code,
    case when choice_code in ('YES', 'NO') then 'ballot_measure' else 'candidate_contest' end as contest_type,
    votes,
    source_file
from {{ ref('stg_sov_district_results') }}
where {{ sf_civic_as_of_cutoff() }} is null
   or certified_date <= {{ sf_civic_as_of_cutoff() }}
