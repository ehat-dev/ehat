-- A corrected edition can remove an exception. Recompute the expected flag from the recorded
-- outcome and threshold and ensure contradictory counts cannot contribute to a vote share.
with expected as (
    select *,
        case
            when outcome not in ('passed', 'failed') or required_yes_share is null or yes_votes is null or no_votes is null then 0
            when (outcome = 'passed') <> case
                when threshold_type = 'majority' then 2 * yes_votes > yes_votes + no_votes
                when threshold_type = 'two_thirds' then 3 * yes_votes >= 2 * (yes_votes + no_votes)
                else 100 * yes_votes >= round(100 * required_yes_share) * (yes_votes + no_votes)
            end then 1 else 0
        end as expected_exception
    from {{ ref('dim_ballot_propositions') }}
)
select ballot_measure_id
from expected
where is_outcome_threshold_exception <> expected_exception
   or (expected_exception = 1 and (
       consistent_yes_votes is not null or consistent_total_votes is not null or yes_share is not null
   ))
