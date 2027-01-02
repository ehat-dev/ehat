select seismic_event_id
from {{ ref('fct_earthquakes') }}
where (event_type <> 'earthquake' and (is_earthquake = 1 or is_significant_earthquake = 1 or earthquake_magnitude is not null))
   or (event_type = 'earthquake' and is_earthquake = 0)
