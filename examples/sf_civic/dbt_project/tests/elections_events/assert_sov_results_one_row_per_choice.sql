-- The same result can be published in several workbooks; loading it twice would double the votes.
select election_date, sov_district_id, contest_code, choice_code, count(*) as row_count
from {{ ref('fct_sov_district_results') }}
group by election_date, sov_district_id, contest_code, choice_code
having count(*) > 1
