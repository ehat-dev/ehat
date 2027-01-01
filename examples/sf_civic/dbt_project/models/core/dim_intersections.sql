{{ config(materialized='table') }}

-- Every intersection in San Francisco, assembled deterministically from deduplicated dim_street_blocks
-- endpoints (from_intersection_cnn / to_intersection_cnn) plus signalized fallback CNNs from
-- stg_traffic_signals (zero mutable fact-table dependencies), enriched with SFMTA Traffic Signal & APS flags.
with block_legs as (
    select
        b.from_intersection_cnn as intersection_cnn,
        b.street_name as street_a,
        b.from_street as street_b,
        bn.neighborhood_name as neighborhood_name,
        nullif(b.supervisor_district_num, 0) as supervisor_district_num,
        b.from_lat as lat,
        b.from_lon as lon,
        1 as src_priority
    from {{ ref('dim_street_blocks') }} b
    left join {{ ref('dim_neighborhoods') }} bn
        on b.neighborhood_id = bn.neighborhood_id
    where b.from_intersection_cnn is not null
    union all
    select
        b.to_intersection_cnn as intersection_cnn,
        b.street_name as street_a,
        b.to_street as street_b,
        bn.neighborhood_name as neighborhood_name,
        nullif(b.supervisor_district_num, 0) as supervisor_district_num,
        b.to_lat as lat,
        b.to_lon as lon,
        1 as src_priority
    from {{ ref('dim_street_blocks') }} b
    left join {{ ref('dim_neighborhoods') }} bn
        on b.neighborhood_id = bn.neighborhood_id
    where b.to_intersection_cnn is not null
),
block_stats as (
    select
        intersection_cnn,
        avg(lat) as latitude,
        avg(lon) as longitude,
        count(*) as connected_block_legs
    from block_legs
    group by intersection_cnn
),
signal_fallback as (
    select
        s.intersection_cnn as intersection_cnn,
        {{ null_str() }} as street_a,
        {{ null_str() }} as street_b,
        s.neighborhood_name as neighborhood_name,
        {{ null_int() }} as supervisor_district_num,
        {{ null_dbl() }} as lat,
        {{ null_dbl() }} as lon,
        2 as src_priority
    from {{ ref('stg_traffic_signals') }} s
    left join block_stats bs
        on s.intersection_cnn = bs.intersection_cnn
    where s.intersection_cnn is not null
      and bs.intersection_cnn is null
),
all_candidates as (
    select * from block_legs
    union all
    select * from signal_fallback
),
rep_node as (
    select *
    from (
        select
            *,
            row_number() over (
                partition by intersection_cnn
                order by
                    src_priority asc,
                    case when neighborhood_name is not null then 0 else 1 end asc,
                    case when supervisor_district_num is not null then 0 else 1 end asc,
                    case when street_a is not null and street_b is not null and street_a != street_b then 0 else 1 end asc,
                    street_a asc,
                    street_b asc,
                    neighborhood_name asc,
                    supervisor_district_num asc
            ) as rn
        from all_candidates
    ) t
    where rn = 1
),
signals as (
    select
        intersection_cnn,
        max({{ bool_flag("ped_signal_flag in ('ALL', 'SOME PHASES', 'Y', 'YES', '1', 'TRUE')") }}) as has_ped_signal,
        max({{ bool_flag("aps_flag like 'APS%' or aps_flag in ('Y', 'YES', '1', 'TRUE')") }}) as has_accessible_ped_signal,
        max({{ bool_flag("ped_actuated_flag not in ('NONE', 'N', 'NO', 'N.A.', 'PENDING', 'FUTURE') and ped_actuated_flag is not null") }}) as has_ped_actuated_signal
    from {{ ref('stg_traffic_signals') }}
    group by intersection_cnn
)

select
    r.intersection_cnn as intersection_cnn,
    r.street_a as primary_street,
    r.street_b as cross_street,
    concat(coalesce(r.street_a, 'UNKNOWN'), ' & ', coalesce(r.street_b, 'UNKNOWN')) as intersection_name,
    nh.neighborhood_id as neighborhood_id,
    coalesce(r.supervisor_district_num, nh.primary_supervisor_district_num) as supervisor_district_num,
    nh.primary_precinct_id as precinct_id,
    coalesce(nullif(sd.tenant_id, ''), nullif(nh.primary_tenant_id, ''), 'tenant_sf_citywide') as tenant_id,
    coalesce(bs.latitude, r.lat) as latitude,
    coalesce(bs.longitude, r.lon) as longitude,
    coalesce(bs.connected_block_legs, 0) as connected_block_legs,
    {{ bool_flag('s.intersection_cnn is not null') }} as has_traffic_signal,
    coalesce(s.has_ped_signal, 0) as has_ped_signal,
    coalesce(s.has_accessible_ped_signal, 0) as has_accessible_ped_signal,
    coalesce(s.has_ped_actuated_signal, 0) as has_ped_actuated_signal
from rep_node r
left join block_stats bs
    on r.intersection_cnn = bs.intersection_cnn
left join signals s
    on r.intersection_cnn = s.intersection_cnn
left join {{ ref('dim_neighborhoods') }} nh
    on r.neighborhood_name = nh.neighborhood_name
left join {{ ref('dim_supervisor_districts') }} sd
    on coalesce(r.supervisor_district_num, nh.primary_supervisor_district_num) = sd.supervisor_district_num
