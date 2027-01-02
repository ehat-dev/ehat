{{ config(materialized='incremental', unique_key='txn_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- SFMTA Parking Meter revenue transactions normalized to post_id, surrogate geo_id -> dim_geo_hierarchy,
-- and tenant_id.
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
    geo_id,
    tenant_id,
    'MTA' as department_code
from {{ ref('int_parking_transactions') }}
