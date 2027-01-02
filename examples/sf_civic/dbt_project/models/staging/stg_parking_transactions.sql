{{ config(materialized='view') }}

with raw_norm as (
    select
        {{ norm_str('transmission_datetime') }} as transmission_datetime,
        {{ norm_str('post_id') }} as post_id,
        {{ norm_upper('street_block') }} as street_block_label,
        {{ norm_upper('payment_type') }} as payment_type,
        {{ norm_upper('meter_event_type') }} as meter_event_type,
        {{ to_ts('session_start_dt') }} as session_start_ts,
        {{ to_dt('session_start_dt') }} as session_date,
        {{ to_ts('session_end_dt') }} as session_end_ts,
        coalesce({{ to_dec('gross_paid_amt', 18, 2) }}, {{ dec_zero(18, 2) }}) as gross_paid_usd,
        {{ norm_str('session_start_dt') }} as raw_session_start_dt,
        {{ norm_str('gross_paid_amt') }} as raw_gross_paid_amt
    from {{ source('sf_civic_raw', 'raw_parking_transactions') }}
    where {{ norm_str('transmission_datetime') }} is not null
      and {{ to_dt('session_start_dt') }} is not null
),
numbered as (
    select
        *,
        row_number() over (
            partition by
                coalesce(post_id, ''),
                coalesce(transmission_datetime, ''),
                coalesce(raw_session_start_dt, ''),
                coalesce(raw_gross_paid_amt, ''),
                coalesce(payment_type, ''),
                coalesce(meter_event_type, '')
            order by coalesce(street_block_label, '') asc
        ) as row_ord
    from raw_norm
)

select
    -- Deterministic composite surrogate key invariant to `--as-of` masking of `session_end_dt`
    -- (DataSF imvp-dq3v has no guaranteed unique PK; keying on transmission_datetime alone can drop concurrent posts).
    {{ sha256_hex(
        "concat("
        ~ "coalesce(post_id, ''), '|', "
        ~ "coalesce(transmission_datetime, ''), '|', "
        ~ "coalesce(raw_session_start_dt, ''), '|', "
        ~ "coalesce(raw_gross_paid_amt, ''), '|', "
        ~ "coalesce(payment_type, ''), '|', "
        ~ "coalesce(meter_event_type, ''), '|', "
        ~ "cast(row_ord as varchar))"
    ) }} as txn_id,
    post_id,
    street_block_label,
    payment_type,
    meter_event_type,
    session_start_ts,
    session_date,
    session_end_ts,
    gross_paid_usd
from numbered
