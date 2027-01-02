-- The published yes fraction is an independent copy of the vote counts: it must agree (one row is published
-- rounded to a tenth), and a fraction must never exist without parsed counts. The row-count guard keeps the comparison from passing on nothing.
with compared as (
    select
        {{ to_dbl('r.percent_vote_yes') }} as published_share,
        d.yes_votes as yes_votes,
        d.yes_votes + d.no_votes as total_votes
    from {{ source('sf_civic_raw', 'raw_ballot_propositions') }} r
    inner join {{ ref('dim_ballot_propositions') }} d
        on {{ md5_hex(norm_str('r.source_row_id')) }} = d.ballot_measure_id
)
select share_count, bad_count
from (
    select
        count(published_share) as share_count,
        sum(case
            when published_share is null then 0
            when total_votes is null then 1
            when abs(published_share - {{ cast_dbl('yes_votes') }} / total_votes) > 0.0001
             and abs(published_share - floor(10 * {{ cast_dbl('yes_votes') }} / total_votes + 0.5) / 10) > 0.0001 then 1
            else 0
        end) as bad_count
    from compared
) t
cross join (
    select coalesce({{ sf_civic_as_of_cutoff() }}, {{ to_dt('max(as_of_date)') }}) as cutoff
    from sf_civic_raw._sf_civic_preset_meta
) m
-- The local archive was published as a batch on March 25. Earlier replays must have no rows.
where bad_count > 0
   or case when m.cutoff < {{ to_dt("'2024-03-25'") }} then share_count <> 0
           else share_count < 1900 end
