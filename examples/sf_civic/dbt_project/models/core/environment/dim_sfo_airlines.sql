{{ config(materialized='table') }}

with airlines as (
    select airline_name, airline_iata_code from {{ ref('stg_sfo_passengers') }}
    union all
    select airline_name, airline_iata_code from {{ ref('stg_sfo_landings') }}
)

select
    airline_name,
    min(airline_iata_code) as airline_iata_code
from airlines
where airline_name is not null
group by airline_name
