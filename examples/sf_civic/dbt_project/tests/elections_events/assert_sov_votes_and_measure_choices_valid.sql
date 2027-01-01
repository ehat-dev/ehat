-- Votes are never negative, and a measure has exactly one yes and one no row per district.
select election_date, sov_district_id, contest_code
from {{ ref('fct_sov_district_results') }}
group by election_date, sov_district_id, contest_code
having min(votes) < 0
    or (
        max(case when contest_type = 'ballot_measure' then 1 else 0 end) = 1
        and (
            count(*) <> 2
            or sum(case when choice_code = 'YES' then 1 else 0 end) <> 1
            or sum(case when choice_code = 'NO' then 1 else 0 end) <> 1
        )
    )
