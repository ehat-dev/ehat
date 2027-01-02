select ride_id, duration_seconds
from {{ ref('fct_bike_trips') }}
where duration_seconds < 0
