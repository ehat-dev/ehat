-- Fails if an SF station lacks geography or a regional tenant, or a station outside the city (Daly City, SFO) has either.
select s.station_code
from {{ ref('int_bart_stations') }} s
left join {{ ref('dim_geo_hierarchy') }} g on s.geo_id = g.geo_id
where (s.is_sf_station = 1 and (
        s.block_cnn is null or s.neighborhood_id is null or s.precinct_id is null
        or s.tenant_id = 'tenant_sf_citywide' or coalesce(g.geo_grain, '') <> 'block'))
   or (s.is_sf_station = 0 and (
        s.neighborhood_name is not null or s.tenant_id <> 'tenant_sf_citywide' or coalesce(g.geo_grain, '') <> 'citywide_unknown'))
union all
select 'sf_station_count' as station_code
from (select sum(is_sf_station) as n from {{ ref('int_bart_stations') }}) c
-- The shared geography model also builds this input over an empty source stub in non-BART suites.
where c.n <> 8 and exists (select 1 from {{ source('sf_civic_raw', 'raw_bart_stations') }})
