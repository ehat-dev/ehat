-- Full-suite consumer parity test for `dim_geo_hierarchy`:
--   1) Verifies non-orphan `geo_id` AND exact 4-tuple `(block_cnn, neighborhood_id, precinct_id, supervisor_district_num)`
--      equality between EVERY core consumer (`fct_*` including BOTH `start_geo_id` & `end_geo_id` on `fct_bike_trips`,
--      `dim_businesses_scd2`, and `dim_muni_stops`) joined to `dim_geo_hierarchy` vs its `int_*` source.
--   2) Independently verifies `fct_fire_ems_calls` precinct attribution against `stg_fire_ems_calls` +
--      `dim_street_blocks` + `dim_neighborhoods` (so nulling Fire/EMS precincts fails even if `int_fire_ems_calls`
--      and `fct_fire_ems_calls` agreed on a NULL precinct).
-- Uses explicit non-colliding aliases on the `dim_geo_hierarchy` projection CTE (`g_geo_id`, `g_block_cnn`, ...)
-- and independent scalar subqueries so ClickHouse 25.12's `query_plan_join_swap_table` analyzer pass never hits
-- Code 49 `Cannot fold actions for projection` when a fact slice is smaller than `dim_geo_hierarchy` under `--as-of`.
-- 100% compatible with ClickHouse 25.12, DuckDB, and Postgres 17.
with geo as (
    select
        geo_id as g_geo_id,
        block_cnn as g_block_cnn,
        neighborhood_id as g_neighborhood_id,
        precinct_id as g_precinct_id,
        supervisor_district_num as g_supervisor_district_num
    from {{ ref('dim_geo_hierarchy') }}
),
fire_stg_dedup as (
    select
        dispatch_row_id,
        neighborhood_name
    from (
        select
            dispatch_row_id,
            neighborhood_name,
            row_number() over (
                partition by dispatch_row_id
                order by available_ts desc nulls last, on_scene_ts desc nulls last, received_ts desc nulls last, dispatch_row_id asc
            ) as rn
        from {{ ref('stg_fire_ems_calls') }}
    ) t
    where rn = 1
),
checks as (
    select
        'fct_311_cases_geo_parity' as check_name,
        (
            select cast(count(*) as bigint)
            from (
                select
                    f.case_id as pk,
                    f.geo_id as f_geo_id,
                    i.case_id as i_pk,
                    i.block_cnn as i_block_cnn,
                    i.neighborhood_id as i_neighborhood_id,
                    i.precinct_id as i_precinct_id,
                    i.supervisor_district_num as i_supervisor_district_num
                from {{ ref('fct_311_cases') }} f
                left join {{ ref('int_311_cases') }} i
                    on f.case_id = i.case_id
            ) x
            left join geo g
                on x.f_geo_id = g.g_geo_id
            where x.f_geo_id is null or x.f_geo_id = '' or g.g_geo_id is null or g.g_geo_id = '' or x.i_pk is null
               or coalesce(g.g_block_cnn, -1) != coalesce(x.i_block_cnn, -1)
               or coalesce(g.g_neighborhood_id, '__NULL__') != coalesce(x.i_neighborhood_id, '__NULL__')
               or coalesce(g.g_precinct_id, '__NULL__') != coalesce(x.i_precinct_id, '__NULL__')
               or coalesce(g.g_supervisor_district_num, -1) != coalesce(x.i_supervisor_district_num, -1)
        ) as bad_cnt
    union all
    select
        'fct_311_open_backlog_geo_parity' as check_name,
        (
            select cast(count(*) as bigint)
            from (
                select
                    f.backlog_snapshot_key as pk,
                    f.geo_id as f_geo_id,
                    i.backlog_snapshot_key as i_pk,
                    i.block_cnn as i_block_cnn,
                    i.neighborhood_id as i_neighborhood_id,
                    i.precinct_id as i_precinct_id,
                    i.supervisor_district_num as i_supervisor_district_num
                from {{ ref('fct_311_open_backlog') }} f
                left join {{ ref('int_311_open_backlog') }} i
                    on f.backlog_snapshot_key = i.backlog_snapshot_key
            ) x
            left join geo g
                on x.f_geo_id = g.g_geo_id
            where x.f_geo_id is null or x.f_geo_id = '' or g.g_geo_id is null or g.g_geo_id = '' or x.i_pk is null
               or coalesce(g.g_block_cnn, -1) != coalesce(x.i_block_cnn, -1)
               or coalesce(g.g_neighborhood_id, '__NULL__') != coalesce(x.i_neighborhood_id, '__NULL__')
               or coalesce(g.g_precinct_id, '__NULL__') != coalesce(x.i_precinct_id, '__NULL__')
               or coalesce(g.g_supervisor_district_num, -1) != coalesce(x.i_supervisor_district_num, -1)
        ) as bad_cnt
    union all
    select
        'fct_traffic_crashes_geo_parity' as check_name,
        (
            select cast(count(*) as bigint)
            from (
                select
                    f.crash_id as pk,
                    f.geo_id as f_geo_id,
                    i.crash_id as i_pk,
                    i.block_cnn as i_block_cnn,
                    i.neighborhood_id as i_neighborhood_id,
                    i.precinct_id as i_precinct_id,
                    i.supervisor_district_num as i_supervisor_district_num
                from {{ ref('fct_traffic_crashes') }} f
                left join {{ ref('int_traffic_crashes') }} i
                    on f.crash_id = i.crash_id
            ) x
            left join geo g
                on x.f_geo_id = g.g_geo_id
            where x.f_geo_id is null or x.f_geo_id = '' or g.g_geo_id is null or g.g_geo_id = '' or x.i_pk is null
               or coalesce(g.g_block_cnn, -1) != coalesce(x.i_block_cnn, -1)
               or coalesce(g.g_neighborhood_id, '__NULL__') != coalesce(x.i_neighborhood_id, '__NULL__')
               or coalesce(g.g_precinct_id, '__NULL__') != coalesce(x.i_precinct_id, '__NULL__')
               or coalesce(g.g_supervisor_district_num, -1) != coalesce(x.i_supervisor_district_num, -1)
        ) as bad_cnt
    union all
    select
        'fct_sfpd_incidents_geo_parity' as check_name,
        (
            select cast(count(*) as bigint)
            from (
                select
                    f.incident_row_id as pk,
                    f.geo_id as f_geo_id,
                    i.incident_row_id as i_pk,
                    i.block_cnn as i_block_cnn,
                    i.neighborhood_id as i_neighborhood_id,
                    i.precinct_id as i_precinct_id,
                    i.supervisor_district_num as i_supervisor_district_num
                from {{ ref('fct_sfpd_incidents') }} f
                left join {{ ref('int_sfpd_incidents') }} i
                    on f.incident_row_id = i.incident_row_id
            ) x
            left join geo g
                on x.f_geo_id = g.g_geo_id
            where x.f_geo_id is null or x.f_geo_id = '' or g.g_geo_id is null or g.g_geo_id = '' or x.i_pk is null
               or coalesce(g.g_block_cnn, -1) != coalesce(x.i_block_cnn, -1)
               or coalesce(g.g_neighborhood_id, '__NULL__') != coalesce(x.i_neighborhood_id, '__NULL__')
               or coalesce(g.g_precinct_id, '__NULL__') != coalesce(x.i_precinct_id, '__NULL__')
               or coalesce(g.g_supervisor_district_num, -1) != coalesce(x.i_supervisor_district_num, -1)
        ) as bad_cnt
    union all
    select
        'fct_fire_ems_calls_geo_parity' as check_name,
        (
            select cast(count(*) as bigint)
            from (
                select
                    f.dispatch_row_id as pk,
                    f.geo_id as f_geo_id,
                    i.dispatch_row_id as i_pk,
                    i.block_cnn as i_block_cnn,
                    i.neighborhood_id as i_neighborhood_id,
                    i.precinct_id as i_precinct_id,
                    i.supervisor_district_num as i_supervisor_district_num
                from {{ ref('fct_fire_ems_calls') }} f
                left join {{ ref('int_fire_ems_calls') }} i
                    on f.dispatch_row_id = i.dispatch_row_id
            ) x
            left join geo g
                on x.f_geo_id = g.g_geo_id
            where x.f_geo_id is null or x.f_geo_id = '' or g.g_geo_id is null or g.g_geo_id = '' or x.i_pk is null
               or coalesce(g.g_block_cnn, -1) != coalesce(x.i_block_cnn, -1)
               or coalesce(g.g_neighborhood_id, '__NULL__') != coalesce(x.i_neighborhood_id, '__NULL__')
               or coalesce(g.g_precinct_id, '__NULL__') != coalesce(x.i_precinct_id, '__NULL__')
               or coalesce(g.g_supervisor_district_num, -1) != coalesce(x.i_supervisor_district_num, -1)
        ) as bad_cnt
    union all
    select
        'fct_fire_ems_calls_independent_precinct_attribution' as check_name,
        (
            select cast(count(*) as bigint)
            from (
                select
                    f.dispatch_row_id as pk,
                    g.g_precinct_id as g_precinct_id,
                    s.dispatch_row_id as s_pk,
                    coalesce(nh_own.neighborhood_id, b.neighborhood_id) as eff_neighborhood_id,
                    b.precinct_id as block_precinct_id
                from {{ ref('fct_fire_ems_calls') }} f
                left join geo g
                    on f.geo_id = g.g_geo_id
                left join fire_stg_dedup s
                    on f.dispatch_row_id = s.dispatch_row_id
                left join {{ ref('dim_street_blocks') }} b
                    on g.g_block_cnn = b.block_cnn
                left join {{ ref('dim_neighborhoods') }} nh_own
                    on s.neighborhood_name = nh_own.neighborhood_name
            ) e
            left join {{ ref('dim_neighborhoods') }} nh_eff
                on e.eff_neighborhood_id = nh_eff.neighborhood_id
            where e.s_pk is null
               or coalesce(e.g_precinct_id, '__NULL__') != coalesce(coalesce(nh_eff.primary_precinct_id, e.block_precinct_id), '__NULL__')
        ) as bad_cnt
    union all
    select
        'fct_parking_transactions_geo_parity' as check_name,
        (
            select cast(count(*) as bigint)
            from (
                select
                    f.txn_id as pk,
                    f.geo_id as f_geo_id,
                    i.txn_id as i_pk,
                    i.block_cnn as i_block_cnn,
                    i.neighborhood_id as i_neighborhood_id,
                    i.precinct_id as i_precinct_id,
                    i.supervisor_district_num as i_supervisor_district_num
                from {{ ref('fct_parking_transactions') }} f
                left join {{ ref('int_parking_transactions') }} i
                    on f.txn_id = i.txn_id
            ) x
            left join geo g
                on x.f_geo_id = g.g_geo_id
            where x.f_geo_id is null or x.f_geo_id = '' or g.g_geo_id is null or g.g_geo_id = '' or x.i_pk is null
               or coalesce(g.g_block_cnn, -1) != coalesce(x.i_block_cnn, -1)
               or coalesce(g.g_neighborhood_id, '__NULL__') != coalesce(x.i_neighborhood_id, '__NULL__')
               or coalesce(g.g_precinct_id, '__NULL__') != coalesce(x.i_precinct_id, '__NULL__')
               or coalesce(g.g_supervisor_district_num, -1) != coalesce(x.i_supervisor_district_num, -1)
        ) as bad_cnt
    union all
    select
        'fct_building_permits_geo_parity' as check_name,
        (
            select cast(count(*) as bigint)
            from (
                select
                    f.permit_record_id as pk,
                    f.geo_id as f_geo_id,
                    i.permit_record_id as i_pk,
                    i.block_cnn as i_block_cnn,
                    i.neighborhood_id as i_neighborhood_id,
                    i.precinct_id as i_precinct_id,
                    i.supervisor_district_num as i_supervisor_district_num
                from {{ ref('fct_building_permits') }} f
                left join {{ ref('int_building_permits') }} i
                    on f.permit_record_id = i.permit_record_id
            ) x
            left join geo g
                on x.f_geo_id = g.g_geo_id
            where x.f_geo_id is null or x.f_geo_id = '' or g.g_geo_id is null or g.g_geo_id = '' or x.i_pk is null
               or coalesce(g.g_block_cnn, -1) != coalesce(x.i_block_cnn, -1)
               or coalesce(g.g_neighborhood_id, '__NULL__') != coalesce(x.i_neighborhood_id, '__NULL__')
               or coalesce(g.g_precinct_id, '__NULL__') != coalesce(x.i_precinct_id, '__NULL__')
               or coalesce(g.g_supervisor_district_num, -1) != coalesce(x.i_supervisor_district_num, -1)
        ) as bad_cnt
    union all
    select
        'fct_evictions_geo_parity' as check_name,
        (
            select cast(count(*) as bigint)
            from (
                select
                    f.eviction_id as pk,
                    f.geo_id as f_geo_id,
                    i.eviction_id as i_pk,
                    i.block_cnn as i_block_cnn,
                    i.neighborhood_id as i_neighborhood_id,
                    i.precinct_id as i_precinct_id,
                    i.supervisor_district_num as i_supervisor_district_num
                from {{ ref('fct_evictions') }} f
                left join {{ ref('int_evictions') }} i
                    on f.eviction_id = i.eviction_id
            ) x
            left join geo g
                on x.f_geo_id = g.g_geo_id
            where x.f_geo_id is null or x.f_geo_id = '' or g.g_geo_id is null or g.g_geo_id = '' or x.i_pk is null
               or coalesce(g.g_block_cnn, -1) != coalesce(x.i_block_cnn, -1)
               or coalesce(g.g_neighborhood_id, '__NULL__') != coalesce(x.i_neighborhood_id, '__NULL__')
               or coalesce(g.g_precinct_id, '__NULL__') != coalesce(x.i_precinct_id, '__NULL__')
               or coalesce(g.g_supervisor_district_num, -1) != coalesce(x.i_supervisor_district_num, -1)
        ) as bad_cnt
    union all
    select
        'fct_bike_trips_start_geo_parity' as check_name,
        (
            select cast(count(*) as bigint)
            from (
                select
                    f.ride_id as pk,
                    f.start_geo_id as f_geo_id,
                    i.ride_id as i_pk,
                    i.start_block_cnn as i_block_cnn,
                    i.start_neighborhood_id as i_neighborhood_id,
                    i.start_precinct_id as i_precinct_id,
                    i.start_supervisor_district_num as i_supervisor_district_num
                from {{ ref('fct_bike_trips') }} f
                left join {{ ref('int_bike_trips') }} i
                    on f.ride_id = i.ride_id
            ) x
            left join geo g
                on x.f_geo_id = g.g_geo_id
            where x.f_geo_id is null or x.f_geo_id = '' or g.g_geo_id is null or g.g_geo_id = '' or x.i_pk is null
               or coalesce(g.g_block_cnn, -1) != coalesce(x.i_block_cnn, -1)
               or coalesce(g.g_neighborhood_id, '__NULL__') != coalesce(x.i_neighborhood_id, '__NULL__')
               or coalesce(g.g_precinct_id, '__NULL__') != coalesce(x.i_precinct_id, '__NULL__')
               or coalesce(g.g_supervisor_district_num, -1) != coalesce(x.i_supervisor_district_num, -1)
        ) as bad_cnt
    union all
    select
        'fct_bike_trips_end_geo_parity' as check_name,
        (
            select cast(count(*) as bigint)
            from (
                select
                    f.ride_id as pk,
                    f.end_geo_id as f_geo_id,
                    i.ride_id as i_pk,
                    i.end_block_cnn as i_block_cnn,
                    i.end_neighborhood_id as i_neighborhood_id,
                    i.end_precinct_id as i_precinct_id,
                    i.end_supervisor_district_num as i_supervisor_district_num
                from {{ ref('fct_bike_trips') }} f
                left join {{ ref('int_bike_trips') }} i
                    on f.ride_id = i.ride_id
            ) x
            left join geo g
                on x.f_geo_id = g.g_geo_id
            where x.f_geo_id is null or x.f_geo_id = '' or g.g_geo_id is null or g.g_geo_id = '' or x.i_pk is null
               or coalesce(g.g_block_cnn, -1) != coalesce(x.i_block_cnn, -1)
               or coalesce(g.g_neighborhood_id, '__NULL__') != coalesce(x.i_neighborhood_id, '__NULL__')
               or coalesce(g.g_precinct_id, '__NULL__') != coalesce(x.i_precinct_id, '__NULL__')
               or coalesce(g.g_supervisor_district_num, -1) != coalesce(x.i_supervisor_district_num, -1)
        ) as bad_cnt
    union all
    select
        'dim_businesses_scd2_geo_parity' as check_name,
        (
            select cast(count(*) as bigint)
            from (
                select
                    f.business_location_id as pk,
                    f.geo_id as f_geo_id,
                    i.business_location_id as i_pk,
                    i.block_cnn as i_block_cnn,
                    i.neighborhood_id as i_neighborhood_id,
                    i.precinct_id as i_precinct_id,
                    i.supervisor_district_num as i_supervisor_district_num
                from {{ ref('dim_businesses_scd2') }} f
                left join {{ ref('int_businesses_scd2') }} i
                    on f.business_location_id = i.business_location_id
            ) x
            left join geo g
                on x.f_geo_id = g.g_geo_id
            where x.f_geo_id is null or x.f_geo_id = '' or g.g_geo_id is null or g.g_geo_id = '' or x.i_pk is null
               or coalesce(g.g_block_cnn, -1) != coalesce(x.i_block_cnn, -1)
               or coalesce(g.g_neighborhood_id, '__NULL__') != coalesce(x.i_neighborhood_id, '__NULL__')
               or coalesce(g.g_precinct_id, '__NULL__') != coalesce(x.i_precinct_id, '__NULL__')
               or coalesce(g.g_supervisor_district_num, -1) != coalesce(x.i_supervisor_district_num, -1)
        ) as bad_cnt
    union all
    select
        'dim_muni_stops_geo_parity' as check_name,
        (
            select cast(count(*) as bigint)
            from (
                select
                    f.muni_stop_id as pk,
                    f.geo_id as f_geo_id,
                    i.muni_stop_id as i_pk,
                    i.block_cnn as i_block_cnn,
                    i.neighborhood_id as i_neighborhood_id,
                    i.precinct_id as i_precinct_id,
                    i.supervisor_district_num as i_supervisor_district_num
                from {{ ref('dim_muni_stops') }} f
                left join {{ ref('int_muni_stops') }} i
                    on f.muni_stop_id = i.muni_stop_id
            ) x
            left join geo g
                on x.f_geo_id = g.g_geo_id
            where x.f_geo_id is null or x.f_geo_id = '' or g.g_geo_id is null or g.g_geo_id = '' or x.i_pk is null
               or coalesce(g.g_block_cnn, -1) != coalesce(x.i_block_cnn, -1)
               or coalesce(g.g_neighborhood_id, '__NULL__') != coalesce(x.i_neighborhood_id, '__NULL__')
               or coalesce(g.g_precinct_id, '__NULL__') != coalesce(x.i_precinct_id, '__NULL__')
               or coalesce(g.g_supervisor_district_num, -1) != coalesce(x.i_supervisor_district_num, -1)
        ) as bad_cnt
)
select
    check_name,
    bad_cnt
from checks
where bad_cnt > 0
