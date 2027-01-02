{{ config(materialized='table') }}

-- Deterministic conformance boundary & torture fixture table exercising:
--   1. NULL event_date vs 1970-01-01 Unix epoch (ClickHouse `is_null_date` cache key separation)
--   2. Date32 extremes (1900-01-01 and 2299-12-31)
--   3. Large DECIMAL(18,2) overflow sums (4 x 4e15 = 16e15+ > 10^16 max DECIMAL(18,2), testing toDecimal256)
--   4. Special-character string escaping (O'Brien, C:\temp, 50%_x!) for P1.8 LIKE / equality / search_prefix
--   5. Real point-in-time SCD2 joins including EXACT transition boundary day (`2025-02-01`)
--      and unequal group sizes exposing naive average-of-averages rollup errors
--   6. Explicit cross-tenant FK row (`edge_10_cross_tenant_ref`) for governed tenant isolation assertions
select
    'edge_01_scd2_v1' as edge_event_id,
    'biz_001' as biz_key,
    'tenant_sf_central' as tenant_id,
    {{ to_dt("'2025-01-15'") }} as event_date,
    {{ to_ts("'2025-01-15 10:00:00'") }} as updated_ts,
    'O''Brien' as label_text,
    {{ to_dec("'4000000000000000.01'", 18, 2) }} as amount_usd,
    cast(120 as bigint) as latency_ms
union all
select
    'edge_02_scd2_v2' as edge_event_id,
    'biz_001' as biz_key,
    'tenant_sf_central' as tenant_id,
    {{ to_dt("'2025-02-15'") }} as event_date,
    {{ to_ts("'2025-02-15 10:00:00'") }} as updated_ts,
    concat('C:', {{ literal_backslash() }}, 'temp') as label_text,
    {{ to_dec("'4000000000000000.02'", 18, 2) }} as amount_usd,
    cast(240 as bigint) as latency_ms
union all
select
    'edge_03_scd2_nw_v1' as edge_event_id,
    'biz_002' as biz_key,
    'tenant_sf_north_west' as tenant_id,
    {{ to_dt("'2025-01-20'") }} as event_date,
    {{ to_ts("'2025-01-20 10:00:00'") }} as updated_ts,
    '50%_x!' as label_text,
    {{ to_dec("'4000000000000000.03'", 18, 2) }} as amount_usd,
    cast(180 as bigint) as latency_ms
union all
select
    'edge_04_scd2_nw_v2' as edge_event_id,
    'biz_002' as biz_key,
    'tenant_sf_north_west' as tenant_id,
    {{ to_dt("'2025-03-05'") }} as event_date,
    {{ to_ts("'2025-03-05 10:00:00'") }} as updated_ts,
    'normal_label' as label_text,
    {{ to_dec("'4000000000000000.04'", 18, 2) }} as amount_usd,
    cast(360 as bigint) as latency_ms
union all
select
    'edge_05_null_date' as edge_event_id,
    'biz_003' as biz_key,
    'tenant_sf_south' as tenant_id,
    {{ null_dt() }} as event_date,
    {{ to_ts("'2025-01-02 00:00:00'") }} as updated_ts,
    'null_date_row' as label_text,
    {{ to_dec("'100.50'", 18, 2) }} as amount_usd,
    cast(50 as bigint) as latency_ms
union all
select
    'edge_06_epoch_1970' as edge_event_id,
    'biz_003' as biz_key,
    'tenant_sf_south' as tenant_id,
    {{ to_dt("'1970-01-01'") }} as event_date,
    {{ to_ts("'2025-01-02 00:00:00'") }} as updated_ts,
    'epoch_1970_row' as label_text,
    {{ to_dec("'200.75'", 18, 2) }} as amount_usd,
    cast(75 as bigint) as latency_ms
union all
select
    'edge_07_date32_min' as edge_event_id,
    'biz_004' as biz_key,
    'tenant_sf_citywide' as tenant_id,
    {{ to_dt("'1900-01-01'") }} as event_date,
    {{ to_ts("'2025-01-02 00:00:00'") }} as updated_ts,
    'date32_min_row' as label_text,
    {{ to_dec("'10.00'", 18, 2) }} as amount_usd,
    cast(10 as bigint) as latency_ms
union all
select
    'edge_08_date32_max' as edge_event_id,
    'biz_004' as biz_key,
    'tenant_sf_citywide' as tenant_id,
    {{ to_dt("'2299-12-31'") }} as event_date,
    {{ to_ts("'2025-01-02 00:00:00'") }} as updated_ts,
    'date32_max_row' as label_text,
    {{ to_dec("'20.00'", 18, 2) }} as amount_usd,
    cast(20 as bigint) as latency_ms
union all
select
    -- Exact SCD2 transition boundary day (2025-02-01 = v1.valid_to_date = v2.valid_from_date):
    -- MUST match strictly 1 row (v2 = tier_high, zero fanout) and creates unequal group size for AVG trap.
    'edge_09_scd2_boundary' as edge_event_id,
    'biz_001' as biz_key,
    'tenant_sf_central' as tenant_id,
    {{ to_dt("'2025-02-01'") }} as event_date,
    {{ to_ts("'2025-02-01 00:00:00'") }} as updated_ts,
    'boundary_transition_row' as label_text,
    {{ to_dec("'500.00'", 18, 2) }} as amount_usd,
    cast(600 as bigint) as latency_ms
union all
select
    -- Deliberate cross-tenant business FK (citywide fact pointing to south-owned biz_003)
    -- so governed tenant RLS queries verify NULL attribution across tenant boundaries.
    'edge_10_cross_tenant_ref' as edge_event_id,
    'biz_003' as biz_key,
    'tenant_sf_citywide' as tenant_id,
    {{ to_dt("'2025-03-10'") }} as event_date,
    {{ to_ts("'2025-03-10 12:00:00'") }} as updated_ts,
    'cross_tenant_ref_row' as label_text,
    {{ to_dec("'50.00'", 18, 2) }} as amount_usd,
    cast(90 as bigint) as latency_ms
union all
select
    -- Second distinct event on 2025-02-01 (biz_001 -> tier_high, tenant_sf_central) so the
    -- materialized `sq_conformance_edge_scd2_daily` saved query ITSELF has unequal bucket sizes
    -- (2 rows on 2025-02-01 avg=750ms vs 1 row on every other bucket -> naive avg-of-avgs 189.5ms vs true 240.45ms!).
    'edge_11_same_day_avg_trap' as edge_event_id,
    'biz_001' as biz_key,
    'tenant_sf_central' as tenant_id,
    {{ to_dt("'2025-02-01'") }} as event_date,
    {{ to_ts("'2025-02-01 18:00:00'") }} as updated_ts,
    'same_day_avg_trap_row' as label_text,
    {{ to_dec("'0.00'", 18, 2) }} as amount_usd,
    cast(900 as bigint) as latency_ms
