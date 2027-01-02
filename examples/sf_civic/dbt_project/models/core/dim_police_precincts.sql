{{ config(materialized='table') }}

-- 10 SFPD Police Precincts keyed by deterministic surrogate precinct_id
-- (reference lookup; multi-tenant precincts do not carry a single tenant_id).
with grouped as (
    select
        precinct_name as precinct_name,
        {{ any_non_null('company_code') }} as company_code,
        max(shape_area) as shape_area
    from {{ ref('stg_police_precincts') }}
    group by precinct_name
)

select
    {{ precinct_surrogate_id('precinct_name') }} as precinct_id,
    precinct_name,
    company_code,
    shape_area
from grouped
