-- Fails if fct_traffic_crashes contains any negative injury or fatality counts.
select crash_id, number_injured, number_killed
from {{ ref('fct_traffic_crashes') }}
where number_injured < 0 or number_killed < 0
