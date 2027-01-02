select parcel_number, closed_roll_year, count(*) as n
from {{ ref('fct_property_tax_rolls') }}
group by parcel_number, closed_roll_year
having count(*) > 1
