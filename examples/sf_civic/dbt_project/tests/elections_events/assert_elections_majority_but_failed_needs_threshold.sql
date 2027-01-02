-- The flag claims a higher threshold defeated the measure, so the threshold must be known and the yes share below it.
select ballot_measure_id, threshold_type, yes_share, required_yes_share
from {{ ref('dim_ballot_propositions') }}
where is_majority_but_failed = 1
  and not (
      threshold_type not in ('majority', 'not_recorded')
      and yes_share is not null
      and yes_share > 0.5
      and yes_share < required_yes_share
  )
