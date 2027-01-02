select permit_segment_id
from {{ ref('fct_street_use_permits') }}
where duration_days < 1
   or (is_end_before_start = 1 and duration_days is not null)
