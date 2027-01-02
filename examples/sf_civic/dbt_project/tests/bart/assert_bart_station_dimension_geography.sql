-- Fails if the public station dimension disagrees with the shared geography: an SF station must carry the neighborhood
-- and district of its block and that district's tenant; a station outside the city has none of them.
select s.station_code
from {{ ref('dim_bart_stations') }} s
left join {{ ref('dim_geo_hierarchy') }} g on s.geo_id = g.geo_id
left join {{ ref('dim_neighborhoods') }} n on g.neighborhood_id = n.neighborhood_id
left join {{ ref('dim_supervisor_districts') }} d on g.supervisor_district_num = d.supervisor_district_num
where g.geo_id is null
   or s.primary_tenant_id is null
   or (s.is_sf_station = 1 and (
        s.station_neighborhood is null or n.neighborhood_name is null or s.station_neighborhood <> n.neighborhood_name
        or s.station_supervisor_district is null or d.supervisor_district_num is null
        or s.station_supervisor_district <> d.supervisor_district_num
        or s.primary_tenant_id <> d.tenant_id))
   or (s.is_sf_station = 0 and (
        s.station_neighborhood is not null or s.station_supervisor_district is not null
        or s.primary_tenant_id <> 'tenant_sf_citywide'))
