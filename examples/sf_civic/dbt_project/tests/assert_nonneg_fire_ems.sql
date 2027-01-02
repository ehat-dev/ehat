select dispatch_row_id, response_time_seconds, dispatch_delay_seconds
from {{ ref('fct_fire_ems_calls') }}
where response_time_seconds < 0 or dispatch_delay_seconds < 0
