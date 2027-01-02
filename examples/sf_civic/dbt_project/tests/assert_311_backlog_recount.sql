-- Independently derives ALL expected daily snapshot dates from dim_time_spine bounded by
-- [sf_civic_window_start, least(sf_civic_window_end, sf_civic_as_of)] via shared sf_civic_backlog_window_end(),
-- FAILS if any expected calendar day is missing from fct_311_open_backlog (or any out-of-window date appears),
-- independently reconstructs the COMPLETE 5-column daily grid
-- (snapshot_date, neighborhood_id, precinct_id, supervisor_district_num, tenant_id) via dim_geo_hierarchy
-- including exact zero-count groups directly from int_311_cases on EVERY SINGLE expected day,
-- rejects duplicate 5-tuple rows, and asserts zero negative counts.
with window_cfg as (
    select
        {{ to_dt("'" ~ var('sf_civic_window_start') ~ "'") }} as win_start,
        {{ sf_civic_backlog_window_end() }} as win_end
),
has_any as (
    select count(*) as cnt
    from {{ ref('int_311_cases') }} c
    cross join window_cfg w
    where c.opened_date is not null
      and c.opened_date <= w.win_end
      and (c.closed_date is null or c.closed_date >= w.win_start)
),
expected_days as (
    select ts.date_day as expected_date
    from {{ ref('dim_time_spine') }} ts
    cross join window_cfg w
    cross join has_any h
    where h.cnt > 0
      and ts.date_day >= w.win_start
      and ts.date_day <= w.win_end
),
observed_days as (
    select distinct snapshot_date as obs_date
    from {{ ref('fct_311_open_backlog') }}
),
missing_snapshot_dates as (
    select
        'missing_snapshot_date' as failure_kind,
        d.expected_date as snapshot_date,
        'ALL' as neighborhood_id,
        'ALL' as precinct_id,
        cast(-1 as bigint) as supervisor_district_num,
        'ALL' as tenant_id,
        cast(0 as bigint) as obs_cnt,
        cast(1 as bigint) as exp_cnt
    from expected_days d
    left join observed_days o
        on d.expected_date = o.obs_date
    where o.obs_date is null
),
extra_snapshot_dates as (
    select
        'extra_snapshot_date' as failure_kind,
        o.obs_date as snapshot_date,
        'ALL' as neighborhood_id,
        'ALL' as precinct_id,
        cast(-1 as bigint) as supervisor_district_num,
        'ALL' as tenant_id,
        cast(1 as bigint) as obs_cnt,
        cast(0 as bigint) as exp_cnt
    from observed_days o
    left join expected_days d
        on o.obs_date = d.expected_date
    where d.expected_date is null
),
negative_rows as (
    select
        'negative_backlog_count' as failure_kind,
        b.snapshot_date as snapshot_date,
        coalesce(g.neighborhood_id, '__NULL__') as neighborhood_id,
        coalesce(g.precinct_id, '__NULL__') as precinct_id,
        cast(coalesce(g.supervisor_district_num, -1) as bigint) as supervisor_district_num,
        b.tenant_id as tenant_id,
        cast(b.open_case_backlog_count as bigint) as obs_cnt,
        cast(0 as bigint) as exp_cnt
    from {{ ref('fct_311_open_backlog') }} b
    left join {{ ref('dim_geo_hierarchy') }} g
        on b.geo_id = g.geo_id
    where b.open_case_backlog_count < 0
),
weather_bounds as (
    select
        cast(count(*) as bigint) as weather_cnt,
        max(weather_date) as max_weather_date
    from {{ ref('dim_weather_daily') }}
),
missing_weather_date as (
    select
        'missing_weather_date_within_coverage' as failure_kind,
        b.snapshot_date as snapshot_date,
        coalesce(g.neighborhood_id, '__NULL__') as neighborhood_id,
        coalesce(g.precinct_id, '__NULL__') as precinct_id,
        cast(coalesce(g.supervisor_district_num, -1) as bigint) as supervisor_district_num,
        b.tenant_id as tenant_id,
        cast(0 as bigint) as obs_cnt,
        cast(1 as bigint) as exp_cnt
    from {{ ref('fct_311_open_backlog') }} b
    cross join weather_bounds wb
    left join {{ ref('dim_geo_hierarchy') }} g
        on b.geo_id = g.geo_id
    where wb.weather_cnt > 0
      and b.snapshot_date <= wb.max_weather_date
      and b.weather_date is null
),
-- Complete 4-column geographic/tenant groups expected on EVERY snapshot day (including 0-backlog rows!).
expected_groups as (
    select distinct
        coalesce(c.neighborhood_id, '__NULL__') as neighborhood_key,
        coalesce(c.precinct_id, '__NULL__') as precinct_key,
        cast(coalesce(c.supervisor_district_num, -1) as bigint) as district_key,
        c.tenant_id as tenant_id
    from {{ ref('int_311_cases') }} c
    cross join window_cfg w
    cross join has_any h
    where h.cnt > 0
      and c.opened_date is not null
      and (c.closed_date is null or c.closed_date >= c.opened_date)
      and (c.opened_date >= w.win_start or c.closed_date is null or c.closed_date >= w.win_start)
),
-- Pre-aggregate active case intervals clamped strictly to [win_start, win_end] at FULL 5-column grain so the
-- independent set-based range join recounts EVERY expected snapshot day & geographic bucket rapidly on
-- ClickHouse, DuckDB & Postgres.
case_intervals as (
    select
        case when c.opened_date < w.win_start then w.win_start else c.opened_date end as eff_open,
        case when c.closed_date is not null and c.closed_date > w.win_end then {{ null_dt() }} else c.closed_date end as eff_close,
        coalesce(c.neighborhood_id, '__NULL__') as neighborhood_key,
        coalesce(c.precinct_id, '__NULL__') as precinct_key,
        cast(coalesce(c.supervisor_district_num, -1) as bigint) as district_key,
        c.tenant_id as tenant_id,
        cast(count(*) as bigint) as case_cnt
    from {{ ref('int_311_cases') }} c
    cross join window_cfg w
    where c.opened_date is not null
      and (c.closed_date is null or c.closed_date >= c.opened_date)
      and c.opened_date <= w.win_end
      and (c.closed_date is null or c.closed_date > w.win_start)
    group by 1, 2, 3, 4, 5, 6
),
recount_pos as (
    select
        d.expected_date as snapshot_date,
        ci.neighborhood_key as neighborhood_key,
        ci.precinct_key as precinct_key,
        ci.district_key as district_key,
        ci.tenant_id as tenant_id,
        cast(sum(ci.case_cnt) as bigint) as exp_cnt
    from expected_days d
    cross join case_intervals ci
    where ci.eff_open <= d.expected_date
      and (ci.eff_close is null or ci.eff_close > d.expected_date)
    group by 1, 2, 3, 4, 5
),
expected_grid as (
    select
        d.expected_date as snapshot_date,
        g.neighborhood_key as neighborhood_key,
        g.precinct_key as precinct_key,
        g.district_key as district_key,
        g.tenant_id as tenant_id,
        cast(coalesce(r.exp_cnt, 0) as bigint) as exp_cnt
    from expected_days d
    cross join expected_groups g
    left join recount_pos r
        on d.expected_date = r.snapshot_date
       and g.neighborhood_key = r.neighborhood_key
       and g.precinct_key = r.precinct_key
       and g.district_key = r.district_key
       and g.tenant_id = r.tenant_id
),
backlog_agg as (
    select
        b.snapshot_date as snapshot_date,
        coalesce(g.neighborhood_id, '__NULL__') as neighborhood_key,
        coalesce(g.precinct_id, '__NULL__') as precinct_key,
        cast(coalesce(g.supervisor_district_num, -1) as bigint) as district_key,
        b.tenant_id as tenant_id,
        cast(count(*) as bigint) as obs_row_cnt,
        cast(sum({{ bool_flag('g.block_cnn is not null') }}) as bigint) as non_null_block_cnt,
        cast(sum(b.open_case_backlog_count) as bigint) as obs_cnt
    from {{ ref('fct_311_open_backlog') }} b
    left join {{ ref('dim_geo_hierarchy') }} g
        on b.geo_id = g.geo_id
    inner join expected_days d
        on b.snapshot_date = d.expected_date
    group by 1, 2, 3, 4, 5
),
mismatches as (
    select
        case
            when b.snapshot_date is null then 'missing_backlog_grid_row'
            when b.obs_row_cnt != 1 then 'duplicate_backlog_grid_row'
            when b.non_null_block_cnt != 0 then 'unexpected_block_grain_on_backlog'
            else 'recount_mismatch_5col'
        end as failure_kind,
        e.snapshot_date as snapshot_date,
        e.neighborhood_key as neighborhood_id,
        e.precinct_key as precinct_id,
        e.district_key as supervisor_district_num,
        e.tenant_id as tenant_id,
        cast(coalesce(b.obs_cnt, -1) as bigint) as obs_cnt,
        cast(e.exp_cnt as bigint) as exp_cnt
    from expected_grid e
    left join backlog_agg b
        on e.snapshot_date = b.snapshot_date
       and e.neighborhood_key = b.neighborhood_key
       and e.precinct_key = b.precinct_key
       and e.district_key = b.district_key
       and e.tenant_id = b.tenant_id
    where b.snapshot_date is null
       or b.obs_row_cnt != 1
       or b.non_null_block_cnt != 0
       or b.obs_cnt != e.exp_cnt
    union all
    select
        'extra_backlog_bucket_5col' as failure_kind,
        b.snapshot_date as snapshot_date,
        b.neighborhood_key as neighborhood_id,
        b.precinct_key as precinct_id,
        b.district_key as supervisor_district_num,
        b.tenant_id as tenant_id,
        cast(b.obs_cnt as bigint) as obs_cnt,
        cast(0 as bigint) as exp_cnt
    from backlog_agg b
    left join expected_grid e
        on b.snapshot_date = e.snapshot_date
       and b.neighborhood_key = e.neighborhood_key
       and b.precinct_key = e.precinct_key
       and b.district_key = e.district_key
       and b.tenant_id = e.tenant_id
    where e.snapshot_date is null
)
select * from missing_snapshot_dates
union all
select * from extra_snapshot_dates
union all
select * from negative_rows
union all
select * from missing_weather_date
union all
select * from mismatches
