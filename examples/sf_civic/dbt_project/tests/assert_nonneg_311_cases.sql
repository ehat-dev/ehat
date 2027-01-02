select case_id, resolution_hours
from {{ ref('fct_311_cases') }}
where resolution_hours < 0
