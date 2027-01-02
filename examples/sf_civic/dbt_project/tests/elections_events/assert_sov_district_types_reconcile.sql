-- Every district type covers the whole city, so a contest reported by several types has the same total in each.
with type_totals as (
    select election_date, contest_code, choice_code, district_type, sum(votes) as votes
    from {{ ref('fct_sov_district_results') }}
    group by election_date, contest_code, choice_code, district_type
)
select election_date, contest_code, choice_code, min(votes) as lowest_total, max(votes) as highest_total
from type_totals
group by election_date, contest_code, choice_code
having min(votes) <> max(votes)
