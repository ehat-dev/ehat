-- County exports also include write-in records. Only their sum is retained.
select result_id
from {{ ref('fct_sov_district_results') }}
where choice_code not in ('YES', 'NO', 'WRITE_IN')
  and (
    substring(choice_code, 1, 7) <> 'OPTION_'
    or coalesce({{ to_int("substring(choice_code, 8)") }}, 0) < 1
  )
