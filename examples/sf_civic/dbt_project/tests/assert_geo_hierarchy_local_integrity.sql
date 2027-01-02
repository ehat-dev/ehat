-- Local suite-safe integrity test for `dim_geo_hierarchy`, `dim_neighborhoods`, and `dim_police_precincts`.
-- Depends ONLY on core geo spine models so it executes on EVERY suite including `--suite muni`:
--   1) Every `dim_geo_hierarchy.geo_id` is non-null and equals `geo_surrogate_id(block_cnn, neighborhood_id, precinct_id, supervisor_district_num)`.
--   2) Every `dim_geo_hierarchy.geo_grain` is non-null and equals `geo_grain_label(block_cnn, neighborhood_id, precinct_id, supervisor_district_num)`.
--   3) Every `dim_geo_hierarchy.geo_id` is unique (zero duplicate surrogate keys).
--   4) Every `dim_neighborhoods.neighborhood_geo_id` resolves to the exact neighborhood-only row
--      `(block_cnn IS NULL, neighborhood_id = n.neighborhood_id, precinct_id IS NULL, supervisor_district_num IS NULL)` in `dim_geo_hierarchy`.
--   5) `dim_neighborhoods.primary_precinct_id` is unconditionally non-null and resolves to `dim_police_precincts`.
-- 100% compatible with ClickHouse 25.12, DuckDB, and Postgres 17.
with checks as (
    select
        'dim_geo_hierarchy_geo_id_mismatch' as check_name,
        cast(count(*) as bigint) as bad_cnt
    from {{ ref('dim_geo_hierarchy') }}
    where geo_id is null
       or geo_id = ''
       or geo_id != {{ geo_surrogate_id('block_cnn', 'neighborhood_id', 'precinct_id', 'supervisor_district_num') }}
    union all
    select
        'dim_geo_hierarchy_geo_grain_mismatch' as check_name,
        cast(count(*) as bigint) as bad_cnt
    from {{ ref('dim_geo_hierarchy') }}
    where geo_grain is null
       or geo_grain = ''
       or geo_grain != {{ geo_grain_label('block_cnn', 'neighborhood_id', 'precinct_id', 'supervisor_district_num') }}
    union all
    select
        'dim_geo_hierarchy_duplicate_geo_id' as check_name,
        cast(count(*) as bigint) as bad_cnt
    from (
        select geo_id
        from {{ ref('dim_geo_hierarchy') }}
        group by geo_id
        having count(*) > 1
    ) d
    union all
    select
        'dim_neighborhoods_orphan_or_impure_neighborhood_geo_id' as check_name,
        cast(count(*) as bigint) as bad_cnt
    from {{ ref('dim_neighborhoods') }} n
    left join {{ ref('dim_geo_hierarchy') }} g
        on n.neighborhood_geo_id = g.geo_id
    where n.neighborhood_geo_id is null
       or n.neighborhood_geo_id = ''
       or g.geo_id is null
       or g.geo_id = ''
       or g.block_cnn is not null
       or coalesce(g.neighborhood_id, '__NULL__') != coalesce(n.neighborhood_id, '__NULL__')
       or g.precinct_id is not null
       or g.supervisor_district_num is not null
    union all
    select
        'dim_neighborhoods_null_or_orphan_primary_precinct_id' as check_name,
        cast(count(*) as bigint) as bad_cnt
    from {{ ref('dim_neighborhoods') }} n
    left join {{ ref('dim_police_precincts') }} p
        on n.primary_precinct_id = p.precinct_id
    where n.primary_precinct_id is null
       or n.primary_precinct_id = ''
       or p.precinct_id is null
       or p.precinct_id = ''
)
select
    check_name,
    bad_cnt
from checks
where bad_cnt > 0
