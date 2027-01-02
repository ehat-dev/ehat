{{ config(materialized='view') }}

select
    {{ to_dt('election_date') }} as election_date,
    {{ to_dt('published_at') }} as published_date,
    {{ norm_str('propletter') }} as proposition_letter,
    {{ norm_str('source_row_id') }} as source_row_id,
    {{ norm_str('pass_fail') }} as pass_fail_code,
    {{ comma_int('vote_counts_yes') }} as yes_votes,
    {{ comma_int('vote_counts_no') }} as no_votes,
    {{ norm_str('percent_required_to_pass') }} as published_threshold,
    {{ norm_str('kind') }} as published_kind,
    {{ norm_str('howplaced') }} as published_how_placed
from {{ source('sf_civic_raw', 'raw_ballot_propositions') }}
where {{ to_dt('election_date') }} is not null
