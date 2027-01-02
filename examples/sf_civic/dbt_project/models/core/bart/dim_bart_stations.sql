{{ config(materialized='table') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

select
    station_code,
    station_name,
    county,
    is_sf_station,
    is_downtown_station,
    is_sfo_airport,
    neighborhood_name as station_neighborhood,
    flow_area,
    supervisor_district_num as station_supervisor_district,
    geo_id,
    tenant_id as primary_tenant_id,
    latitude,
    longitude
from {{ ref('int_bart_stations') }}
