-- Fails if legacy_mart_crashes_enriched drops, duplicates, or alters ANY crash row, measure, or enriched attribute
-- across ALL 33 exposed columns using 100% NULL-safe comparisons across ClickHouse 25.12, DuckDB, and Postgres 17:
-- crash_id, case_id, collision_ts, collision_date, tenant_id, intersection_cnn, intersection_name,
-- has_traffic_signal, has_ped_signal, has_accessible_ped_signal, block_cnn, street_name, street_class_code,
-- has_bike_lane, has_protected_bike_lane, parking_meter_count, muni_stop_count, neighborhood_name, precinct_name,
-- supervisor_district_num, weather_regime, is_rainy_day, precipitation_mm, collision_severity, number_injured,
-- number_killed, is_fatal_crash, involves_pedestrian, involves_cyclist, collision_type, party1_type, party2_type,
-- lighting_condition.
with muni_by_block as (
    select
        mg.block_cnn as block_cnn,
        cast(count(*) as bigint) as muni_stop_count
    from {{ ref('dim_muni_stops') }} s
    inner join {{ ref('dim_geo_hierarchy') }} mg
        on s.geo_id = mg.geo_id
    where mg.block_cnn is not null
    group by mg.block_cnn
),
expected as (
    select
        c.crash_id as crash_id,
        coalesce(c.case_id, '__NULL__') as exp_case_id,
        c.collision_ts as exp_collision_ts,
        c.collision_date as exp_collision_date,
        coalesce(c.tenant_id, '__NULL__') as exp_tenant_id,
        case when c.intersection_cnn is null then cast(-999999 as bigint) else cast(c.intersection_cnn as bigint) end as exp_intersection_cnn,
        coalesce(i.intersection_name, '__NULL__') as exp_intersection_name,
        case when g.block_cnn is null then cast(-999999 as bigint) else cast(g.block_cnn as bigint) end as exp_block_cnn,
        coalesce(b.street_class_code, '__NULL__') as exp_street_class_code,
        case when g.supervisor_district_num is null then cast(-999999 as bigint) else cast(g.supervisor_district_num as bigint) end as exp_supervisor_district_num,
        case when c.number_injured is null then cast(-999999 as bigint) else cast(c.number_injured as bigint) end as exp_number_injured,
        case when c.number_killed is null then cast(-999999 as bigint) else cast(c.number_killed as bigint) end as exp_number_killed,
        case when c.is_fatal_crash is null then cast(-999999 as bigint) else cast(c.is_fatal_crash as bigint) end as exp_is_fatal_crash,
        case when c.involves_pedestrian is null then cast(-999999 as bigint) else cast(c.involves_pedestrian as bigint) end as exp_involves_pedestrian,
        case when c.involves_cyclist is null then cast(-999999 as bigint) else cast(c.involves_cyclist as bigint) end as exp_involves_cyclist,
        coalesce(c.collision_severity, '__NULL__') as exp_collision_severity,
        coalesce(c.collision_type, '__NULL__') as exp_collision_type,
        coalesce(c.party1_type, '__NULL__') as exp_party1_type,
        coalesce(c.party2_type, '__NULL__') as exp_party2_type,
        coalesce(c.lighting_condition, '__NULL__') as exp_lighting_condition,
        coalesce(nh.neighborhood_name, '__NULL__') as exp_neighborhood_name,
        coalesce(pr.precinct_name, '__NULL__') as exp_precinct_name,
        coalesce(b.street_name, '__NULL__') as exp_street_name,
        case when b.has_bike_lane is null then cast(0 as bigint) else cast(b.has_bike_lane as bigint) end as exp_has_bike_lane,
        case when b.has_protected_bike_lane is null then cast(0 as bigint) else cast(b.has_protected_bike_lane as bigint) end as exp_has_protected_bike_lane,
        case when b.parking_meter_count is null then cast(0 as bigint) else cast(b.parking_meter_count as bigint) end as exp_parking_meter_count,
        case when i.has_traffic_signal is null then cast(0 as bigint) else cast(i.has_traffic_signal as bigint) end as exp_has_traffic_signal,
        case when i.has_ped_signal is null then cast(0 as bigint) else cast(i.has_ped_signal as bigint) end as exp_has_ped_signal,
        case when i.has_accessible_ped_signal is null then cast(0 as bigint) else cast(i.has_accessible_ped_signal as bigint) end as exp_has_accessible_ped_signal,
        case when ms.muni_stop_count is null then cast(0 as bigint) else cast(ms.muni_stop_count as bigint) end as exp_muni_stop_count,
        coalesce(w.weather_regime, '__NULL__') as exp_weather_regime,
        cast(w.is_rainy_day as bigint) as exp_is_rainy_day,
        {{ cast_dbl('w.precipitation_mm') }} as exp_precipitation_mm
    from {{ ref('fct_traffic_crashes') }} c
    left join {{ ref('dim_geo_hierarchy') }} g
        on c.geo_id = g.geo_id
    left join {{ ref('dim_neighborhoods') }} nh
        on g.neighborhood_id = nh.neighborhood_id
    left join {{ ref('dim_police_precincts') }} pr
        on g.precinct_id = pr.precinct_id
    left join {{ ref('dim_intersections') }} i
        on c.intersection_cnn = i.intersection_cnn
    left join {{ ref('dim_street_blocks') }} b
        on g.block_cnn = b.block_cnn
    left join muni_by_block ms
        on g.block_cnn = ms.block_cnn
    left join {{ ref('dim_weather_daily') }} w
        on c.weather_date = w.weather_date
),
core as (
    select
        count(*) as row_cnt,
        coalesce(sum(number_injured), 0) as injured_sum,
        coalesce(sum(number_killed), 0) as killed_sum,
        coalesce(sum(is_fatal_crash), 0) as fatal_sum,
        coalesce(sum(involves_pedestrian), 0) as ped_sum,
        coalesce(sum(involves_cyclist), 0) as cyc_sum
    from {{ ref('fct_traffic_crashes') }}
),
mart as (
    select
        count(*) as row_cnt,
        coalesce(sum(number_injured), 0) as injured_sum,
        coalesce(sum(number_killed), 0) as killed_sum,
        coalesce(sum(is_fatal_crash), 0) as fatal_sum,
        coalesce(sum(involves_pedestrian), 0) as ped_sum,
        coalesce(sum(involves_cyclist), 0) as cyc_sum
    from {{ ref('legacy_mart_crashes_enriched') }}
),
summary_mismatch as (
    select
        'summary_parity_mismatch' as failure_kind,
        cast(m.row_cnt as varchar) as detail
    from mart m
    cross join core c
    where m.row_cnt != c.row_cnt
       or m.injured_sum != c.injured_sum
       or m.killed_sum != c.killed_sum
       or m.fatal_sum != c.fatal_sum
       or m.ped_sum != c.ped_sum
       or m.cyc_sum != c.cyc_sum
),
missing_or_mismatched as (
    select
        'missing_or_mismatched_crash_in_mart' as failure_kind,
        e.crash_id as detail
    from expected e
    left join {{ ref('legacy_mart_crashes_enriched') }} m
        on e.crash_id = m.crash_id
    where m.crash_id is null
       or coalesce(m.case_id, '__NULL__') != e.exp_case_id
       or (m.collision_ts is null and e.exp_collision_ts is not null)
       or (m.collision_ts is not null and e.exp_collision_ts is null)
       or (m.collision_ts is not null and e.exp_collision_ts is not null and m.collision_ts != e.exp_collision_ts)
       or (m.collision_date is null and e.exp_collision_date is not null)
       or (m.collision_date is not null and e.exp_collision_date is null)
       or (m.collision_date is not null and e.exp_collision_date is not null and m.collision_date != e.exp_collision_date)
       or coalesce(m.tenant_id, '__NULL__') != e.exp_tenant_id
       or (case when m.intersection_cnn is null then cast(-999999 as bigint) else cast(m.intersection_cnn as bigint) end) != e.exp_intersection_cnn
       or coalesce(m.intersection_name, '__NULL__') != e.exp_intersection_name
       or (case when m.block_cnn is null then cast(-999999 as bigint) else cast(m.block_cnn as bigint) end) != e.exp_block_cnn
       or coalesce(m.street_class_code, '__NULL__') != e.exp_street_class_code
       or (case when m.supervisor_district_num is null then cast(-999999 as bigint) else cast(m.supervisor_district_num as bigint) end) != e.exp_supervisor_district_num
       or (case when m.number_injured is null then cast(-999999 as bigint) else cast(m.number_injured as bigint) end) != e.exp_number_injured
       or (case when m.number_killed is null then cast(-999999 as bigint) else cast(m.number_killed as bigint) end) != e.exp_number_killed
       or (case when m.is_fatal_crash is null then cast(-999999 as bigint) else cast(m.is_fatal_crash as bigint) end) != e.exp_is_fatal_crash
       or (case when m.involves_pedestrian is null then cast(-999999 as bigint) else cast(m.involves_pedestrian as bigint) end) != e.exp_involves_pedestrian
       or (case when m.involves_cyclist is null then cast(-999999 as bigint) else cast(m.involves_cyclist as bigint) end) != e.exp_involves_cyclist
       or coalesce(m.collision_severity, '__NULL__') != e.exp_collision_severity
       or coalesce(m.collision_type, '__NULL__') != e.exp_collision_type
       or coalesce(m.party1_type, '__NULL__') != e.exp_party1_type
       or coalesce(m.party2_type, '__NULL__') != e.exp_party2_type
       or coalesce(m.lighting_condition, '__NULL__') != e.exp_lighting_condition
       or coalesce(m.neighborhood_name, '__NULL__') != e.exp_neighborhood_name
       or coalesce(m.precinct_name, '__NULL__') != e.exp_precinct_name
       or coalesce(m.street_name, '__NULL__') != e.exp_street_name
       or (case when m.has_bike_lane is null then cast(-999999 as bigint) else cast(m.has_bike_lane as bigint) end) != e.exp_has_bike_lane
       or (case when m.has_protected_bike_lane is null then cast(-999999 as bigint) else cast(m.has_protected_bike_lane as bigint) end) != e.exp_has_protected_bike_lane
       or (case when m.parking_meter_count is null then cast(-999999 as bigint) else cast(m.parking_meter_count as bigint) end) != e.exp_parking_meter_count
       or (case when m.has_traffic_signal is null then cast(-999999 as bigint) else cast(m.has_traffic_signal as bigint) end) != e.exp_has_traffic_signal
       or (case when m.has_ped_signal is null then cast(-999999 as bigint) else cast(m.has_ped_signal as bigint) end) != e.exp_has_ped_signal
       or (case when m.has_accessible_ped_signal is null then cast(-999999 as bigint) else cast(m.has_accessible_ped_signal as bigint) end) != e.exp_has_accessible_ped_signal
       or (case when m.muni_stop_count is null then cast(-999999 as bigint) else cast(m.muni_stop_count as bigint) end) != e.exp_muni_stop_count
       or coalesce(m.weather_regime, '__NULL__') != e.exp_weather_regime
       or (m.is_rainy_day is null) != (e.exp_is_rainy_day is null)
       or m.is_rainy_day != e.exp_is_rainy_day
       or (m.precipitation_mm is null) != (e.exp_precipitation_mm is null)
       or abs({{ cast_dbl('m.precipitation_mm') }} - e.exp_precipitation_mm) > 1e-6
),
extra_in_mart as (
    select
        'extra_crash_in_mart' as failure_kind,
        m.crash_id as detail
    from {{ ref('legacy_mart_crashes_enriched') }} m
    left join {{ ref('fct_traffic_crashes') }} c
        on m.crash_id = c.crash_id
    where c.crash_id is null
)
select * from summary_mismatch
union all
select * from missing_or_mismatched
union all
select * from extra_in_mart
