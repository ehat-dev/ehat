{{ config(materialized='incremental', unique_key='txn_id') }}

-- SFMTA Parking Meter revenue transactions joined via post_id -> dim_parking_meters ->
-- validated block_cnn, surrogate geo_id, and district-consistent tenant_id.
with dedup as (
    select *
    from (
        select
            *,
            row_number() over (
                partition by txn_id
                order by session_start_ts desc nulls last, session_end_ts desc nulls last, gross_paid_usd desc nulls last, txn_id asc
            ) as rn
        from {{ ref('stg_parking_transactions') }}
    ) t
    where rn = 1
),
resolved as (
    select
        t.txn_id as txn_id,
        m.post_id as post_id,
        t.post_id as raw_post_id,
        t.session_start_ts as session_start_ts,
        t.session_date as session_date,
        w.weather_date as weather_date,
        t.session_end_ts as session_end_ts,
        case
            when t.session_end_ts is not null and t.session_start_ts is not null and t.session_end_ts >= t.session_start_ts
            then {{ diff_seconds('t.session_start_ts', 't.session_end_ts') }} / 60.0
            else null
        end as paid_minutes,
        t.gross_paid_usd as gross_paid_usd,
        t.payment_type as payment_type,
        t.meter_event_type as meter_event_type,
        t.street_block_label as street_block_label,
        b.block_cnn as block_cnn,
        m.neighborhood_id as neighborhood_id,
        m.precinct_id as precinct_id,
        m.supervisor_district_num as supervisor_district_num,
        coalesce(
            nullif(nullif(sd.tenant_id, ''), 'tenant_sf_citywide'),
            nullif(nullif(m.tenant_id, ''), 'tenant_sf_citywide'),
            nullif(nullif(b.tenant_id, ''), 'tenant_sf_citywide'),
            'tenant_sf_citywide'
        ) as tenant_id
    from dedup t
    left join {{ ref('dim_parking_meters') }} m
        on t.post_id = m.post_id
    left join {{ ref('dim_street_blocks') }} b
        on nullif(m.block_cnn, 0) = b.block_cnn
    left join {{ ref('dim_supervisor_districts') }} sd
        on nullif(m.supervisor_district_num, 0) = sd.supervisor_district_num
    left join {{ ref('dim_weather_daily') }} w
        on t.session_date = w.weather_date
)

select
    txn_id,
    post_id,
    raw_post_id,
    session_start_ts,
    session_date,
    weather_date,
    session_end_ts,
    paid_minutes,
    gross_paid_usd,
    payment_type,
    meter_event_type,
    street_block_label,
    block_cnn,
    neighborhood_id,
    precinct_id,
    supervisor_district_num,
    {{ geo_surrogate_id('block_cnn', 'neighborhood_id', 'precinct_id', 'supervisor_district_num') }} as geo_id,
    tenant_id
from resolved
