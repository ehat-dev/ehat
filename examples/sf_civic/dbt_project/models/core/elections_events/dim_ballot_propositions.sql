{{ config(materialized='table') }}

with typed as (
    select
        election_date,
        proposition_letter,
        source_row_id,
        yes_votes,
        no_votes,
        published_kind,
        published_how_placed,
        case
            when pass_fail_code = 'P' then 'passed'
            when pass_fail_code = 'F' then 'failed'
            else 'not_recorded'
        end as outcome,
        case
            when published_threshold in ('50%+1', '50% +1') then 'majority'
            when published_threshold in ('66.67%', '66 ⅔%', '66 ⅔%+1') then 'two_thirds'
            when published_threshold in ('55%', '55%+1') then 'fifty_five_percent'
            when published_threshold = '60%' then 'sixty_percent'
            else 'not_recorded'
        end as threshold_type,
        case
            when published_kind in ('Withdrawn', 'Not Placed on Ballot', 'Failed to Qualify', 'Consolidated into another Proposition', 'NA', 'Unknown')
                then 'not_on_ballot'
            when published_kind = 'Charter Amendment' then 'charter_amendment'
            when published_kind = 'Ordinance' then 'ordinance'
            when published_kind = 'Policy Declaration' then 'policy_declaration'
            when lower(published_kind) like '%bond%' then 'bond'
            when lower(published_kind) like '%tax%' then 'tax'
            else 'other'
        end as measure_type
    from {{ ref('stg_ballot_propositions') }}
    where {{ sf_civic_as_of_cutoff() }} is null
       or (published_date <= {{ sf_civic_as_of_cutoff() }} and election_date <= {{ sf_civic_as_of_cutoff() }})
),

checked as (
    select
        *,
        -- Integer arithmetic keeps the two-thirds boundary exact.
        {{ bool_flag("""coalesce(
            outcome in ('passed', 'failed')
            and (outcome = 'passed') <> case threshold_type
                when 'majority' then yes_votes > no_votes
                when 'two_thirds' then 3 * yes_votes >= 2 * (yes_votes + no_votes)
                when 'fifty_five_percent' then 100 * yes_votes >= 55 * (yes_votes + no_votes)
                when 'sixty_percent' then 100 * yes_votes >= 60 * (yes_votes + no_votes)
            end, false)""") }} as is_outcome_threshold_exception
    from typed
)

select
    {{ md5_hex('source_row_id') }} as ballot_measure_id,
    election_date,
    cast(extract(year from election_date) as bigint) as election_year,
    cast(extract(year from election_date) as bigint) - cast(extract(year from election_date) as bigint) % 10 as election_decade,
    proposition_letter,
    measure_type,
    published_kind,
    published_how_placed,
    {{ bool_flag("measure_type <> 'not_on_ballot'") }} as is_on_ballot,
    outcome,
    {{ bool_flag("outcome = 'passed'") }} as is_passed,
    {{ bool_flag("outcome in ('passed', 'failed')") }} as has_recorded_outcome,
    threshold_type,
    case threshold_type
        when 'majority' then 0.5
        when 'two_thirds' then 2.0 / 3.0
        when 'fifty_five_percent' then 0.55
        when 'sixty_percent' then 0.6
    end as required_yes_share,
    yes_votes,
    no_votes,
    case when no_votes is not null and is_outcome_threshold_exception = 0 then yes_votes end as consistent_yes_votes,
    case when is_outcome_threshold_exception = 0 then yes_votes + no_votes end as consistent_total_votes,
    case
        when is_outcome_threshold_exception = 0 and yes_votes + no_votes > 0
            then {{ cast_dbl('yes_votes') }} / {{ cast_dbl('yes_votes + no_votes') }}
    end as yes_share,
    {{ bool_flag("coalesce(
        outcome = 'failed'
        and yes_votes > no_votes
        and threshold_type in ('two_thirds', 'sixty_percent', 'fifty_five_percent')
        and is_outcome_threshold_exception = 0, false)") }} as is_majority_but_failed,
    is_outcome_threshold_exception,
    'REG' as department_code
from checked
