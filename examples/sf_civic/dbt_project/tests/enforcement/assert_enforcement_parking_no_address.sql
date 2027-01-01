-- The download keeps the hundred block, the side of the street and a coarse point: never a house number or an exact point.
select citation_id, block_start, street_name, latitude, longitude
from {{ ref('stg_parking_citations') }}
where block_start % 100 <> 0
   or {{ enforcement_house_number('street_name') }} is not null
   or abs(latitude * 2000.0 - floor(latitude * 2000.0 + 0.5)) > 0.000001
   or abs(longitude * 2000.0 - floor(longitude * 2000.0 + 0.5)) > 0.000001
