{{ config(materialized='incremental', unique_key='result_id') }}

select
    result_id,
    election_date,
    certified_date,
    sov_district_id,
    district_type,
    case when district_type = 'supervisorial' then district_num end as supervisor_district_num,
    contest_code,
    contest_type,
    choice_code,
    'REG' as department_code,
    votes,
    case when choice_code = 'YES' then votes when choice_code = 'NO' then 0 end as yes_votes,
    source_file
from {{ ref('int_sov_district_results') }}
