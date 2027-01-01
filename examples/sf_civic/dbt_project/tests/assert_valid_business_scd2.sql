-- Fails if:
--   1) Any dim_businesses_scd2 row has an inverted validity interval (valid_from_date > valid_to_date), OR
--   2) Any row's final valid_from_date, valid_to_date, or has_inverted_source_dates disagrees with
--      independently derived source dates from stg_businesses, OR
--   3) Any expected business_location_id is missing from dim_businesses_scd2.
with src_dedup as (
    select *
    from (
        select
            business_location_id,
            case
                when location_start_date is not null and dba_start_date is not null
                then greatest(location_start_date, dba_start_date)
                else coalesce(location_start_date, dba_start_date)
            end as raw_valid_from_date,
            case
                when location_end_date is not null and dba_end_date is not null
                then least(location_end_date, dba_end_date)
                else coalesce(location_end_date, dba_end_date)
            end as raw_valid_to_date,
            row_number() over (
                partition by business_location_id
                order by
                    coalesce(location_start_date, dba_start_date) desc nulls last,
                    coalesce(location_end_date, dba_end_date) desc nulls last,
                    certificate_number asc nulls last,
                    business_account_id asc nulls last,
                    business_location_id asc
            ) as rn
        from {{ ref('stg_businesses') }}
    ) t
    where rn = 1
),
expected as (
    select
        business_location_id,
        raw_valid_from_date as expected_source_start_date,
        coalesce(
            case
                when raw_valid_from_date is not null and raw_valid_to_date is not null and raw_valid_from_date > raw_valid_to_date
                then raw_valid_to_date
                else raw_valid_from_date
            end,
            {{ to_dt("'1900-01-01'") }}
        ) as expected_valid_from_date,
        raw_valid_to_date as expected_valid_to_date,
        {{ bool_flag('raw_valid_from_date is not null and raw_valid_to_date is not null and raw_valid_from_date > raw_valid_to_date') }} as expected_inverted,
        {{ bool_flag('raw_valid_from_date is null') }} as expected_missing_start
    from src_dedup
),
bad_dim_rows as (
    select
        'dim_row_mismatch' as violation,
        d.business_location_id as business_location_id,
        d.valid_from_date as valid_from_date,
        d.valid_to_date as valid_to_date,
        cast(d.has_inverted_source_dates as bigint) as obs_inverted,
        cast(coalesce(e.expected_inverted, -1) as bigint) as exp_inverted
    from {{ ref('dim_businesses_scd2') }} d
    left join expected e
        on d.business_location_id = e.business_location_id
    where d.valid_from_date is null
       or (d.valid_to_date is not null and d.valid_from_date > d.valid_to_date)
       or e.business_location_id is null
       or d.has_inverted_source_dates != e.expected_inverted
       or d.has_missing_source_start_date != e.expected_missing_start
       or d.valid_from_date != e.expected_valid_from_date
       or (d.source_start_date is null and e.expected_source_start_date is not null)
       or (d.source_start_date is not null and e.expected_source_start_date is null)
       or (d.source_start_date is not null and e.expected_source_start_date is not null and d.source_start_date != e.expected_source_start_date)
       or (d.valid_to_date is null and e.expected_valid_to_date is not null)
       or (d.valid_to_date is not null and e.expected_valid_to_date is null)
       or (d.valid_to_date is not null and e.expected_valid_to_date is not null and d.valid_to_date != e.expected_valid_to_date)
       or (d.has_inverted_source_dates = 1 and (d.valid_to_date is null or d.valid_from_date != d.valid_to_date))
),
missing_dim_rows as (
    select
        'missing_business_in_dim' as violation,
        e.business_location_id as business_location_id,
        e.expected_valid_from_date as valid_from_date,
        e.expected_valid_to_date as valid_to_date,
        cast(-1 as bigint) as obs_inverted,
        cast(e.expected_inverted as bigint) as exp_inverted
    from expected e
    left join {{ ref('dim_businesses_scd2') }} d
        on e.business_location_id = d.business_location_id
    where d.business_location_id is null
)
select * from bad_dim_rows
union all
select * from missing_dim_rows
