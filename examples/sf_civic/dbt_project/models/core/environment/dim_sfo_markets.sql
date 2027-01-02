{{ config(materialized='table') }}

with markets as (
    select geo_summary from {{ ref('stg_sfo_passengers') }}
    union all
    select geo_summary from {{ ref('stg_sfo_landings') }}
)

select distinct geo_summary
from markets
where geo_summary is not null
