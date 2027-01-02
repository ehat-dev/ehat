{{ config(materialized='table') }}

-- 41 official SF Analysis Neighborhoods keyed by deterministic surrogate neighborhood_id,
-- joined to their modal Supervisor District and canonical SFPD precinct_id (stable across all suites).
with block_dist as (
    select
        neighborhood_name,
        supervisor_district_num,
        count(*) as block_cnt
    from {{ ref('stg_street_blocks') }}
    where neighborhood_name is not null
      and supervisor_district_num is not null
      and supervisor_district_num != 0
    group by neighborhood_name, supervisor_district_num
),
primary_dist as (
    select
        neighborhood_name,
        supervisor_district_num
    from (
        select
            neighborhood_name,
            supervisor_district_num,
            row_number() over (partition by neighborhood_name order by block_cnt desc nulls last, supervisor_district_num asc nulls last) as rn
        from block_dist
    ) t
    where rn = 1
),
grouped as (
    select
        n.neighborhood_name as neighborhood_name,
        max(n.area_acres) as area_acres,
        max(n.area_sq_miles) as area_sq_miles,
        {{ any_non_null('pd.supervisor_district_num') }} as primary_supervisor_district_num,
        {{ any_non_null('pp.precinct_id') }} as primary_precinct_id,
        coalesce(nullif({{ any_non_null('sd.tenant_id') }}, ''), 'tenant_sf_citywide') as primary_tenant_id,
        {{ to_dt("'2023-12-01'") }} as boundary_effective_date
    from {{ ref('stg_neighborhoods') }} n
    left join primary_dist pd
        on n.neighborhood_name = pd.neighborhood_name
    left join {{ ref('sf_neighborhood_precincts') }} np
        on n.neighborhood_name = np.neighborhood_name
    left join {{ ref('dim_police_precincts') }} pp
        on np.primary_precinct_name = pp.precinct_name
    left join {{ ref('dim_supervisor_districts') }} sd
        on pd.supervisor_district_num = sd.supervisor_district_num
    group by n.neighborhood_name
)

select
    {{ neighborhood_surrogate_id('neighborhood_name') }} as neighborhood_id,
    {{ geo_surrogate_id(null_str(), neighborhood_surrogate_id('neighborhood_name'), null_str(), null_int()) }} as neighborhood_geo_id,
    neighborhood_name,
    area_acres,
    area_sq_miles,
    primary_supervisor_district_num,
    primary_precinct_id,
    primary_tenant_id,
    boundary_effective_date
from grouped
