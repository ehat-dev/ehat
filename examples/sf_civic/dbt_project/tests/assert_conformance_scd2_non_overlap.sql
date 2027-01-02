-- Fails if dim_conformance_scd2 contains inverted intervals, overlapping half-open [valid_from_date, valid_to_date)
-- intervals for any natural key biz_key, ANY continuity gap between consecutive versions (prev.valid_to_date != next.valid_from_date),
-- or anything other than EXACTLY ONE terminal open (valid_to_date IS NULL) row per natural key biz_key.
with invalid_bounds as (
    select
        'inverted_or_empty_interval' as violation,
        biz_key,
        scd2_row_id as row_a,
        scd2_row_id as row_b
    from {{ ref('dim_conformance_scd2') }}
    where valid_from_date is null
       or (valid_to_date is not null and valid_from_date >= valid_to_date)
),
overlapping_pairs as (
    select
        'overlapping_half_open_interval' as violation,
        a.biz_key,
        a.scd2_row_id as row_a,
        b.scd2_row_id as row_b
    from {{ ref('dim_conformance_scd2') }} a
    inner join {{ ref('dim_conformance_scd2') }} b
        on a.biz_key = b.biz_key
       and a.scd2_row_id < b.scd2_row_id
       and a.valid_from_date < coalesce(b.valid_to_date, {{ to_dt("'2299-12-31'") }})
       and b.valid_from_date < coalesce(a.valid_to_date, {{ to_dt("'2299-12-31'") }})
),
ordered_versions as (
    select
        biz_key,
        scd2_row_id,
        valid_from_date,
        valid_to_date,
        row_number() over (partition by biz_key order by valid_from_date asc, scd2_row_id asc) as rn
    from {{ ref('dim_conformance_scd2') }}
),
continuity_gaps as (
    select
        'continuity_gap_between_versions' as violation,
        curr.biz_key as biz_key,
        curr.scd2_row_id as row_a,
        nxt.scd2_row_id as row_b
    from ordered_versions curr
    inner join ordered_versions nxt
        on curr.biz_key = nxt.biz_key
       and curr.rn + 1 = nxt.rn
    where curr.valid_to_date is null
       or curr.valid_to_date != nxt.valid_from_date
),
open_version_counts as (
    select
        'invalid_terminal_open_count' as violation,
        biz_key,
        min(scd2_row_id) as row_a,
        max(scd2_row_id) as row_b
    from {{ ref('dim_conformance_scd2') }}
    group by biz_key
    having sum({{ bool_flag('valid_to_date is null') }}) != 1
)
select * from invalid_bounds
union all
select * from overlapping_pairs
union all
select * from continuity_gaps
union all
select * from open_version_counts
