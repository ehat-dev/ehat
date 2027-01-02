-- Permit numbers or a neutral key only: any other text could name a site.
select completion_id
from {{ ref('fct_housing_production') }}
where not {{ property_matches('completion_id', '^([0-9]{7,12}(S|_100%)?|unnumbered-row[-._~][0-9a-z._~-]+)$') }}
