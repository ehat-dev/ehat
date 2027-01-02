-- No free text from development agreements should reach the warehouse.
select project_key
from {{ source('sf_civic_raw', 'raw_development_pipeline') }}
where has_development_agreement is null or has_development_agreement not in ('0', '1')
