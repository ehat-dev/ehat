{{ config(materialized='table') }}

-- The seed holds the geography of the San Francisco stations: a nearest-block search would give Daly City an SF block
-- and pick map lines that are not streets for Powell Street and Balboa Park. Other stations get the
-- citywide_unknown geography and the citywide tenant, like any row without an SF location.
with seed as (
    select
        {{ norm_upper('station_code') }} as station_code,
        {{ norm_str('county') }} as county,
        {{ norm_str('neighborhood_name') }} as neighborhood_name,
        {{ to_int('supervisor_district_num') }} as supervisor_district_num,
        {{ norm_upper('police_precinct_name') }} as police_precinct_name,
        {{ to_int('block_cnn') }} as block_cnn
    from {{ ref('bart_station_geo') }}
),
joined as (
    select
        s.station_code as station_code,
        s.station_name as station_name,
        s.latitude as latitude,
        s.longitude as longitude,
        g.county as county,
        {{ bool_flag("coalesce(g.county, '') = 'San Francisco'") }} as is_sf_station,
        g.neighborhood_name as neighborhood_name,
        nh.neighborhood_id as neighborhood_id,
        pp.precinct_id as precinct_id,
        g.supervisor_district_num as supervisor_district_num,
        g.block_cnn as block_cnn,
        coalesce(sd.tenant_id, 'tenant_sf_citywide') as tenant_id
    from {{ ref('stg_bart_stations') }} s
    left join seed g
        on s.station_code = g.station_code
    left join {{ ref('dim_neighborhoods') }} nh
        on g.neighborhood_name = nh.neighborhood_name
    left join {{ ref('dim_police_precincts') }} pp
        on g.police_precinct_name = pp.precinct_name
    left join {{ ref('dim_supervisor_districts') }} sd
        on g.supervisor_district_num = sd.supervisor_district_num
)

select
    station_code,
    station_name,
    latitude,
    longitude,
    county,
    is_sf_station,
    {{ bool_flag("station_code in ('EMBR', 'MONT', 'POWL', 'CIVC')") }} as is_downtown_station,
    {{ bool_flag("station_code = 'SFIA'") }} as is_sfo_airport,
    neighborhood_name,
    case when is_sf_station = 1 then neighborhood_name else 'Outside San Francisco' end as flow_area,
    neighborhood_id,
    precinct_id,
    supervisor_district_num,
    block_cnn,
    {{ geo_surrogate_id('block_cnn', 'neighborhood_id', 'precinct_id', 'supervisor_district_num') }} as geo_id,
    tenant_id
from joined
