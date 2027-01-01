-- Reconciles eligible deduplicated raw source counts, BIDIRECTIONAL KEY-SET PARITY (catches swapped IDs!),
-- EXACT PER-KEY VALUE & ATTRIBUTE PARITY (tenant_id & number_injured per crash_id, tenant_id & resolution_hours
-- per case_id, tenant_id & response_time_seconds per dispatch_row_id, tenant_id & is_electric_bike per ride_id,
-- effective_cost_usd & is_issued_within_30d per permit_record_id, gross_paid_usd per txn_id,
-- is_owner_move_in & is_non_payment per eviction_id — catches equal-sum reassignment and attribute shuffles!),
-- and EXACT AGGREGATE VALUE SUMS directly against core fact tables across ALL 8 real civic event facts
-- (plus int_311_cases carry-in reconciliation).
-- 100% compatible with ClickHouse 25.12, DuckDB, and Postgres 17.
with raw_crashes_dedup as (
    select
        crash_id,
        intersection_cnn,
        neighborhood_name,
        supervisor_district_num,
        number_injured
    from (
        select
            {{ norm_str('unique_id') }} as crash_id,
            {{ to_int('cnn_intrsctn_fkey') }} as intersection_cnn,
            {{ norm_neighborhood('analysis_neighborhood') }} as neighborhood_name,
            nullif({{ to_int('supervisor_district') }}, 0) as supervisor_district_num,
            coalesce({{ to_int('number_injured') }}, 0) as number_injured,
            row_number() over (
                partition by {{ norm_str('unique_id') }}
                order by
                    {{ to_ts('data_updated_at') }} desc nulls last,
                    {{ to_ts('collision_datetime') }} desc nulls last,
                    {{ norm_str('case_id_pkey') }} asc nulls last,
                    {{ norm_str('unique_id') }} asc
            ) as rn
        from {{ source('sf_civic_raw', 'raw_traffic_crashes') }}
        where {{ norm_str('unique_id') }} is not null
          and coalesce({{ to_dt('collision_datetime') }}, {{ to_dt('collision_date') }}) is not null
    ) t
    where rn = 1
),
raw_crashes_keys as (
    select crash_id as k from raw_crashes_dedup
),
raw_sfpd_keys as (
    select distinct {{ norm_str('row_id') }} as k
    from {{ source('sf_civic_raw', 'raw_sfpd_incidents') }}
    where {{ norm_str('row_id') }} is not null
      and coalesce({{ to_dt('incident_datetime') }}, {{ to_dt('incident_date') }}) is not null
),
raw_311_dedup as (
    select
        case_id,
        opened_date,
        case
            when closed_ts is not null and opened_ts is not null and closed_ts >= opened_ts
            then {{ cast_dbl(diff_seconds('opened_ts', 'closed_ts')) }} / 3600.0
            else null
        end as resolution_hours,
        neighborhood_name,
        supervisor_district_num
    from (
        select
            {{ norm_str('service_request_id') }} as case_id,
            {{ to_ts('requested_datetime') }} as opened_ts,
            {{ to_dt('requested_datetime') }} as opened_date,
            {{ to_ts('closed_date') }} as closed_ts,
            {{ norm_neighborhood('analysis_neighborhood') }} as neighborhood_name,
            nullif({{ to_int('supervisor_district') }}, 0) as supervisor_district_num,
            row_number() over (
                partition by {{ norm_str('service_request_id') }}
                order by
                    {{ to_ts('updated_datetime') }} desc nulls last,
                    {{ to_ts('closed_date') }} desc nulls last,
                    {{ to_ts('requested_datetime') }} desc nulls last,
                    {{ norm_str('service_request_id') }} asc
            ) as rn
        from {{ source('sf_civic_raw', 'raw_311_cases') }}
        where {{ norm_str('service_request_id') }} is not null
          and {{ to_dt('requested_datetime') }} is not null
    ) t
    where rn = 1
),
raw_311_all_keys as (
    select case_id as k from raw_311_dedup
),
raw_311_win_keys as (
    select case_id as k
    from raw_311_dedup
    where opened_date >= {{ to_dt("'" ~ var('sf_civic_window_start') ~ "'") }}
),
raw_fire_dedup as (
    select
        dispatch_row_id,
        case
            when on_scene_ts is not null and received_ts is not null and on_scene_ts >= received_ts
            then {{ diff_seconds('received_ts', 'on_scene_ts') }}
            else null
        end as response_time_seconds,
        neighborhood_name,
        supervisor_district_num
    from (
        select
            {{ norm_str('rowid') }} as dispatch_row_id,
            {{ to_ts('received_dttm') }} as received_ts,
            {{ to_ts('on_scene_dttm') }} as on_scene_ts,
            {{ norm_neighborhood('neighborhoods_analysis_boundaries') }} as neighborhood_name,
            nullif({{ to_int('supervisor_district') }}, 0) as supervisor_district_num,
            row_number() over (
                partition by {{ norm_str('rowid') }}
                order by
                    {{ to_ts('available_dttm') }} desc nulls last,
                    {{ to_ts('on_scene_dttm') }} desc nulls last,
                    {{ to_ts('received_dttm') }} desc nulls last,
                    {{ norm_str('rowid') }} asc
            ) as rn
        from {{ source('sf_civic_raw', 'raw_fire_ems_calls') }}
        where {{ norm_str('rowid') }} is not null
          and coalesce({{ to_dt('received_dttm') }}, {{ to_dt('call_date') }}) is not null
    ) t
    where rn = 1
),
raw_fire_keys as (
    select dispatch_row_id as k from raw_fire_dedup
),
raw_permits_dedup as (
    select
        permit_record_id,
        case
            when revised_cost_usd is not null and revised_cost_usd > {{ dec_zero(18, 2) }} then revised_cost_usd
            else coalesce(estimated_cost_usd, {{ dec_zero(18, 2) }})
        end as effective_cost_usd,
        {{ bool_flag("issued_date is not null and issued_date >= filed_date and issued_date <= " ~ add_days('filed_date', 30)) }} as is_issued_within_30d
    from (
        select
            {{ norm_str('record_id') }} as permit_record_id,
            {{ norm_str('permit_number') }} as permit_number,
            {{ to_dt('filed_date') }} as filed_date,
            {{ to_dt('status_date') }} as status_date,
            {{ to_dt('last_permit_activity_date') }} as last_activity_date,
            {{ to_dt('issued_date') }} as issued_date,
            {{ to_dec('estimated_cost', 18, 2) }} as estimated_cost_usd,
            {{ to_dec('revised_cost', 18, 2) }} as revised_cost_usd,
            row_number() over (
                partition by {{ norm_str('record_id') }}
                order by
                    {{ to_dt('status_date') }} desc nulls last,
                    {{ to_dt('last_permit_activity_date') }} desc nulls last,
                    {{ to_dt('issued_date') }} desc nulls last,
                    {{ norm_str('permit_number') }} asc nulls last,
                    {{ norm_str('record_id') }} asc
            ) as rn
        from {{ source('sf_civic_raw', 'raw_building_permits') }}
        where {{ norm_str('record_id') }} is not null
          and {{ to_dt('filed_date') }} is not null
    ) t
    where rn = 1
),
raw_evictions_dedup as (
    select
        eviction_id,
        is_non_payment,
        is_owner_move_in
    from (
        select
            {{ norm_str('eviction_id') }} as eviction_id,
            {{ to_dt('file_date') }} as file_date,
            {{ norm_upper('address') }} as normalized_address,
            {{ to_bool_flag('non_payment') }} as is_non_payment,
            {{ to_bool_flag('owner_move_in') }} as is_owner_move_in,
            row_number() over (
                partition by {{ norm_str('eviction_id') }}
                order by
                    {{ to_dt('file_date') }} desc nulls last,
                    {{ norm_upper('address') }} asc nulls last,
                    {{ norm_str('eviction_id') }} asc
            ) as rn
        from {{ source('sf_civic_raw', 'raw_evictions') }}
        where {{ norm_str('eviction_id') }} is not null
          and {{ to_dt('file_date') }} is not null
    ) t
    where rn = 1
),
raw_evictions_keys as (
    select eviction_id as k from raw_evictions_dedup
),
stg_parking_dedup as (
    select
        txn_id,
        gross_paid_usd
    from (
        select
            txn_id,
            gross_paid_usd,
            row_number() over (
                partition by txn_id
                order by session_start_ts desc nulls last, session_end_ts desc nulls last, gross_paid_usd desc nulls last, txn_id asc
            ) as rn
        from {{ ref('stg_parking_transactions') }}
    ) t
    where rn = 1
),
raw_bike_dedup as (
    select
        ride_id,
        is_electric_bike
    from (
        select
            {{ norm_str('ride_id') }} as ride_id,
            {{ bool_flag("lower(coalesce(" ~ norm_str('rideable_type') ~ ", '')) like '%electric%'") }} as is_electric_bike,
            row_number() over (
                partition by {{ norm_str('ride_id') }}
                order by
                    {{ to_ts('started_at') }} desc nulls last,
                    {{ to_ts('ended_at') }} desc nulls last,
                    {{ norm_str('ride_id') }} asc
            ) as rn
        from {{ source('sf_civic_raw', 'raw_bike_trips') }}
        where {{ norm_str('ride_id') }} is not null
          and {{ to_dt('started_at') }} is not null
    ) t
    where rn = 1
),
raw_bike_keys as (
    select ride_id as k from raw_bike_dedup
),
count_and_key_checks as (
    select
        'fct_traffic_crashes' as fact_table,
        'count_and_key_parity' as check_kind,
        (select cast(count(*) as bigint) from raw_crashes_keys) as raw_val,
        (select cast(count(*) as bigint) from {{ ref('fct_traffic_crashes') }}) as core_val,
        (select cast(count(*) as bigint) from raw_crashes_keys r left join (select distinct crash_id as k from {{ ref('fct_traffic_crashes') }} where crash_id is not null) c on r.k = c.k where c.k is null or c.k = '') as missing_in_core,
        (select cast(count(*) as bigint) from {{ ref('fct_traffic_crashes') }} c left join raw_crashes_keys r on c.crash_id = r.k where c.crash_id is null or r.k is null or r.k = '') as extra_in_core
    union all
    select
        'fct_sfpd_incidents' as fact_table,
        'count_and_key_parity' as check_kind,
        (select cast(count(*) as bigint) from raw_sfpd_keys) as raw_val,
        (select cast(count(*) as bigint) from {{ ref('fct_sfpd_incidents') }}) as core_val,
        (select cast(count(*) as bigint) from raw_sfpd_keys r left join (select distinct incident_row_id as k from {{ ref('fct_sfpd_incidents') }} where incident_row_id is not null) c on r.k = c.k where c.k is null or c.k = '') as missing_in_core,
        (select cast(count(*) as bigint) from {{ ref('fct_sfpd_incidents') }} c left join raw_sfpd_keys r on c.incident_row_id = r.k where c.incident_row_id is null or r.k is null or r.k = '') as extra_in_core
    union all
    select
        'int_311_cases' as fact_table,
        'count_and_key_parity' as check_kind,
        (select cast(count(*) as bigint) from raw_311_all_keys) as raw_val,
        (select cast(count(*) as bigint) from {{ ref('int_311_cases') }}) as core_val,
        (select cast(count(*) as bigint) from raw_311_all_keys r left join (select distinct case_id as k from {{ ref('int_311_cases') }} where case_id is not null) c on r.k = c.k where c.k is null or c.k = '') as missing_in_core,
        (select cast(count(*) as bigint) from {{ ref('int_311_cases') }} c left join raw_311_all_keys r on c.case_id = r.k where c.case_id is null or r.k is null or r.k = '') as extra_in_core
    union all
    select
        'fct_311_cases' as fact_table,
        'count_and_key_parity' as check_kind,
        (select cast(count(*) as bigint) from raw_311_win_keys) as raw_val,
        (select cast(count(*) as bigint) from {{ ref('fct_311_cases') }}) as core_val,
        (select cast(count(*) as bigint) from raw_311_win_keys r left join (select distinct case_id as k from {{ ref('fct_311_cases') }} where case_id is not null) c on r.k = c.k where c.k is null or c.k = '') as missing_in_core,
        (select cast(count(*) as bigint) from {{ ref('fct_311_cases') }} c left join raw_311_win_keys r on c.case_id = r.k where c.case_id is null or r.k is null or r.k = '') as extra_in_core
    union all
    select
        'fct_fire_ems_calls' as fact_table,
        'count_and_key_parity' as check_kind,
        (select cast(count(*) as bigint) from raw_fire_keys) as raw_val,
        (select cast(count(*) as bigint) from {{ ref('fct_fire_ems_calls') }}) as core_val,
        (select cast(count(*) as bigint) from raw_fire_keys r left join (select distinct dispatch_row_id as k from {{ ref('fct_fire_ems_calls') }} where dispatch_row_id is not null) c on r.k = c.k where c.k is null or c.k = '') as missing_in_core,
        (select cast(count(*) as bigint) from {{ ref('fct_fire_ems_calls') }} c left join raw_fire_keys r on c.dispatch_row_id = r.k where c.dispatch_row_id is null or r.k is null or r.k = '') as extra_in_core
    union all
    select
        'fct_parking_transactions' as fact_table,
        'count_and_key_parity' as check_kind,
        (
            select cast(count(*) as bigint)
            from {{ source('sf_civic_raw', 'raw_parking_transactions') }}
            where {{ norm_str('transmission_datetime') }} is not null
              and {{ to_dt('session_start_dt') }} is not null
        ) as raw_val,
        (select cast(count(*) as bigint) from {{ ref('fct_parking_transactions') }}) as core_val,
        (select cast(count(*) as bigint) from (select distinct txn_id as k from {{ ref('stg_parking_transactions') }} where txn_id is not null) r left join (select distinct txn_id as k from {{ ref('fct_parking_transactions') }} where txn_id is not null) c on r.k = c.k where c.k is null or c.k = '') as missing_in_core,
        (select cast(count(*) as bigint) from {{ ref('fct_parking_transactions') }} c left join (select distinct txn_id as k from {{ ref('stg_parking_transactions') }} where txn_id is not null) r on c.txn_id = r.k where c.txn_id is null or r.k is null or r.k = '') as extra_in_core
    union all
    select
        'fct_building_permits' as fact_table,
        'count_and_key_parity' as check_kind,
        (select cast(count(*) as bigint) from raw_permits_dedup) as raw_val,
        (select cast(count(*) as bigint) from {{ ref('fct_building_permits') }}) as core_val,
        (select cast(count(*) as bigint) from raw_permits_dedup r left join (select distinct permit_record_id as k from {{ ref('fct_building_permits') }} where permit_record_id is not null) c on r.permit_record_id = c.k where c.k is null or c.k = '') as missing_in_core,
        (select cast(count(*) as bigint) from {{ ref('fct_building_permits') }} c left join raw_permits_dedup r on c.permit_record_id = r.permit_record_id where c.permit_record_id is null or r.permit_record_id is null or r.permit_record_id = '') as extra_in_core
    union all
    select
        'fct_evictions' as fact_table,
        'count_and_key_parity' as check_kind,
        (select cast(count(*) as bigint) from raw_evictions_keys) as raw_val,
        (select cast(count(*) as bigint) from {{ ref('fct_evictions') }}) as core_val,
        (select cast(count(*) as bigint) from raw_evictions_keys r left join (select distinct eviction_id as k from {{ ref('fct_evictions') }} where eviction_id is not null) c on r.k = c.k where c.k is null or c.k = '') as missing_in_core,
        (select cast(count(*) as bigint) from {{ ref('fct_evictions') }} c left join raw_evictions_keys r on c.eviction_id = r.k where c.eviction_id is null or r.k is null or r.k = '') as extra_in_core
    union all
    select
        'fct_bike_trips' as fact_table,
        'count_and_key_parity' as check_kind,
        (select cast(count(*) as bigint) from raw_bike_keys) as raw_val,
        (select cast(count(*) as bigint) from {{ ref('fct_bike_trips') }}) as core_val,
        (select cast(count(*) as bigint) from raw_bike_keys r left join (select distinct ride_id as k from {{ ref('fct_bike_trips') }} where ride_id is not null) c on r.k = c.k where c.k is null or c.k = '') as missing_in_core,
        (select cast(count(*) as bigint) from {{ ref('fct_bike_trips') }} c left join raw_bike_keys r on c.ride_id = r.k where c.ride_id is null or r.k is null or r.k = '') as extra_in_core
),
value_sum_checks as (
    select
        'fct_building_permits' as fact_table,
        'effective_cost_usd_sum_parity' as check_kind,
        (select coalesce(sum(effective_cost_usd), {{ dec_zero(18, 2) }}) from raw_permits_dedup) as raw_sum,
        (select coalesce(sum(effective_cost_usd), {{ dec_zero(18, 2) }}) from {{ ref('fct_building_permits') }}) as core_sum
    union all
    select
        'fct_parking_transactions' as fact_table,
        'gross_paid_usd_sum_parity' as check_kind,
        (
            select coalesce(sum(coalesce({{ to_dec('gross_paid_amt', 18, 2) }}, {{ dec_zero(18, 2) }})), {{ dec_zero(18, 2) }})
            from {{ source('sf_civic_raw', 'raw_parking_transactions') }}
            where {{ norm_str('transmission_datetime') }} is not null
              and {{ to_dt('session_start_dt') }} is not null
        ) as raw_sum,
        (select coalesce(sum(gross_paid_usd), {{ dec_zero(18, 2) }}) from {{ ref('fct_parking_transactions') }}) as core_sum
),
-- Per-immutable-key value & attribute reconciliation (catches equal-sum reassignment and attribute shuffles!)
keyed_value_checks as (
    select
        'fct_traffic_crashes' as fact_table,
        'per_key_crash_tenant_and_injured_parity' as check_kind,
        (
            select cast(count(*) as bigint)
            from (
                select
                    r.crash_id as crash_id,
                    r.number_injured as expected_number_injured,
                    c.number_injured as core_number_injured,
                    c.tenant_id as core_tenant_id,
                    coalesce(nh_own.neighborhood_id, i.neighborhood_id, b.neighborhood_id) as eff_neighborhood_id,
                    coalesce(r.supervisor_district_num, i.supervisor_district_num, b.supervisor_district_num) as eff_supervisor_district_num,
                    i.tenant_id as int_tenant_id,
                    b.tenant_id as block_tenant_id
                from raw_crashes_dedup r
                inner join {{ ref('fct_traffic_crashes') }} c
                    on r.crash_id = c.crash_id
                left join {{ ref('dim_geo_hierarchy') }} cg
                    on c.geo_id = cg.geo_id
                left join {{ ref('dim_intersections') }} i
                    on r.intersection_cnn = i.intersection_cnn
                left join {{ ref('dim_street_blocks') }} b
                    on cg.block_cnn = b.block_cnn
                left join {{ ref('dim_neighborhoods') }} nh_own
                    on r.neighborhood_name = nh_own.neighborhood_name
            ) e
            left join {{ ref('dim_neighborhoods') }} nh
                on e.eff_neighborhood_id = nh.neighborhood_id
            left join {{ ref('dim_supervisor_districts') }} sd
                on e.eff_supervisor_district_num = sd.supervisor_district_num
            where e.core_number_injured is null
               or e.expected_number_injured != e.core_number_injured
               or e.core_tenant_id is null
               or e.core_tenant_id = ''
               or coalesce(
                      nullif(nullif(sd.tenant_id, ''), 'tenant_sf_citywide'),
                      nullif(nullif(nh.primary_tenant_id, ''), 'tenant_sf_citywide'),
                      nullif(nullif(e.int_tenant_id, ''), 'tenant_sf_citywide'),
                      nullif(nullif(e.block_tenant_id, ''), 'tenant_sf_citywide'),
                      'tenant_sf_citywide'
                  ) != e.core_tenant_id
        ) as mismatch_cnt
    union all
    select
        'fct_311_cases' as fact_table,
        'per_key_311_tenant_and_resolution_parity' as check_kind,
        (
            select cast(count(*) as bigint)
            from (
                select
                    r.case_id as case_id,
                    r.resolution_hours as expected_resolution_hours,
                    c.resolution_hours as core_resolution_hours,
                    c.tenant_id as core_tenant_id,
                    coalesce(nh_own.neighborhood_id, b.neighborhood_id) as eff_neighborhood_id,
                    coalesce(r.supervisor_district_num, b.supervisor_district_num) as eff_supervisor_district_num,
                    b.tenant_id as block_tenant_id
                from raw_311_dedup r
                inner join {{ ref('fct_311_cases') }} c
                    on r.case_id = c.case_id
                left join {{ ref('dim_geo_hierarchy') }} cg
                    on c.geo_id = cg.geo_id
                left join {{ ref('dim_street_blocks') }} b
                    on cg.block_cnn = b.block_cnn
                left join {{ ref('dim_neighborhoods') }} nh_own
                    on r.neighborhood_name = nh_own.neighborhood_name
                where r.opened_date >= {{ to_dt("'" ~ var('sf_civic_window_start') ~ "'") }}
            ) e
            left join {{ ref('dim_neighborhoods') }} nh
                on e.eff_neighborhood_id = nh.neighborhood_id
            left join {{ ref('dim_supervisor_districts') }} sd
                on e.eff_supervisor_district_num = sd.supervisor_district_num
            where (e.expected_resolution_hours is null and e.core_resolution_hours is not null)
               or (e.expected_resolution_hours is not null and e.core_resolution_hours is null)
               or (
                      e.expected_resolution_hours is not null
                  and e.core_resolution_hours is not null
                  and abs(e.expected_resolution_hours - e.core_resolution_hours) > 1e-9
                  )
               or e.core_tenant_id is null
               or e.core_tenant_id = ''
               or coalesce(
                      nullif(nullif(sd.tenant_id, ''), 'tenant_sf_citywide'),
                      nullif(nullif(nh.primary_tenant_id, ''), 'tenant_sf_citywide'),
                      nullif(nullif(e.block_tenant_id, ''), 'tenant_sf_citywide'),
                      'tenant_sf_citywide'
                  ) != e.core_tenant_id
        ) as mismatch_cnt
    union all
    select
        'fct_fire_ems_calls' as fact_table,
        'per_key_fire_tenant_and_response_parity' as check_kind,
        (
            select cast(count(*) as bigint)
            from (
                select
                    r.dispatch_row_id as dispatch_row_id,
                    r.response_time_seconds as expected_response_time_seconds,
                    c.response_time_seconds as core_response_time_seconds,
                    c.tenant_id as core_tenant_id,
                    coalesce(nh_own.neighborhood_id, b.neighborhood_id) as eff_neighborhood_id,
                    coalesce(r.supervisor_district_num, b.supervisor_district_num) as eff_supervisor_district_num,
                    b.tenant_id as block_tenant_id
                from raw_fire_dedup r
                inner join {{ ref('fct_fire_ems_calls') }} c
                    on r.dispatch_row_id = c.dispatch_row_id
                left join {{ ref('dim_geo_hierarchy') }} cg
                    on c.geo_id = cg.geo_id
                left join {{ ref('dim_street_blocks') }} b
                    on cg.block_cnn = b.block_cnn
                left join {{ ref('dim_neighborhoods') }} nh_own
                    on r.neighborhood_name = nh_own.neighborhood_name
            ) e
            left join {{ ref('dim_neighborhoods') }} nh
                on e.eff_neighborhood_id = nh.neighborhood_id
            left join {{ ref('dim_supervisor_districts') }} sd
                on e.eff_supervisor_district_num = sd.supervisor_district_num
            where (e.expected_response_time_seconds is null and e.core_response_time_seconds is not null)
               or (e.expected_response_time_seconds is not null and e.core_response_time_seconds is null)
               or (
                      e.expected_response_time_seconds is not null
                  and e.core_response_time_seconds is not null
                  and e.expected_response_time_seconds != e.core_response_time_seconds
                  )
               or e.core_tenant_id is null
               or e.core_tenant_id = ''
               or coalesce(
                      nullif(nullif(sd.tenant_id, ''), 'tenant_sf_citywide'),
                      nullif(nullif(nh.primary_tenant_id, ''), 'tenant_sf_citywide'),
                      nullif(nullif(e.block_tenant_id, ''), 'tenant_sf_citywide'),
                      'tenant_sf_citywide'
                  ) != e.core_tenant_id
        ) as mismatch_cnt
    union all
    select
        'fct_bike_trips' as fact_table,
        'per_key_bike_tenant_and_electric_parity' as check_kind,
        (
            select cast(count(*) as bigint)
            from raw_bike_dedup r
            inner join {{ ref('fct_bike_trips') }} c
                on r.ride_id = c.ride_id
            left join {{ ref('dim_geo_hierarchy') }} cg
                on c.start_geo_id = cg.geo_id
            left join {{ ref('dim_street_blocks') }} bs
                on cg.block_cnn = bs.block_cnn
            where c.is_electric_bike is null
               or r.is_electric_bike != c.is_electric_bike
               or c.tenant_id is null
               or c.tenant_id = ''
               or coalesce(nullif(bs.tenant_id, ''), 'tenant_sf_citywide') != c.tenant_id
        ) as mismatch_cnt
    union all
    select
        'fct_building_permits' as fact_table,
        'per_key_effective_cost_and_30d_parity' as check_kind,
        (
            select cast(count(*) as bigint)
            from raw_permits_dedup r
            inner join {{ ref('fct_building_permits') }} c
                on r.permit_record_id = c.permit_record_id
            where c.effective_cost_usd is null
               or r.effective_cost_usd != c.effective_cost_usd
               or c.is_issued_within_30d is null
               or r.is_issued_within_30d != c.is_issued_within_30d
        ) as mismatch_cnt
    union all
    select
        'fct_parking_transactions' as fact_table,
        'per_key_gross_paid_usd_parity' as check_kind,
        (
            select cast(count(*) as bigint)
            from stg_parking_dedup r
            inner join {{ ref('fct_parking_transactions') }} c
                on r.txn_id = c.txn_id
            where c.gross_paid_usd is null
               or r.gross_paid_usd != c.gross_paid_usd
        ) as mismatch_cnt
    union all
    select
        'fct_evictions' as fact_table,
        'per_key_eviction_flags_parity' as check_kind,
        (
            select cast(count(*) as bigint)
            from raw_evictions_dedup r
            inner join {{ ref('fct_evictions') }} c
                on r.eviction_id = c.eviction_id
            where c.is_owner_move_in is null
               or r.is_owner_move_in != c.is_owner_move_in
               or c.is_non_payment is null
               or r.is_non_payment != c.is_non_payment
        ) as mismatch_cnt
)
select
    fact_table,
    check_kind,
    cast(raw_val as varchar) as raw_metric,
    cast(core_val as varchar) as core_metric,
    missing_in_core,
    extra_in_core
from count_and_key_checks
where raw_val != core_val
   or missing_in_core != 0
   or extra_in_core != 0
union all
select
    fact_table,
    check_kind,
    cast(raw_sum as varchar) as raw_metric,
    cast(core_sum as varchar) as core_metric,
    cast(0 as bigint) as missing_in_core,
    cast(0 as bigint) as extra_in_core
from value_sum_checks
where raw_sum != core_sum
union all
select
    fact_table,
    check_kind,
    '0' as raw_metric,
    cast(mismatch_cnt as varchar) as core_metric,
    mismatch_cnt as missing_in_core,
    cast(0 as bigint) as extra_in_core
from keyed_value_checks
where mismatch_cnt != 0
