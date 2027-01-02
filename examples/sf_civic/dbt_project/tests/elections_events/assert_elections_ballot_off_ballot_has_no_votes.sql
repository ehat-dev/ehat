select ballot_measure_id
from {{ ref('dim_ballot_propositions') }}
where is_on_ballot = 0
  and (yes_votes is not null or no_votes is not null or outcome = 'passed')
