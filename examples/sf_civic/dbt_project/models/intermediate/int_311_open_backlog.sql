{{ config(materialized='incremental', unique_key='backlog_snapshot_key') }}

-- Semi-additive daily open 311 case backlog snapshot computed via O(N + D*G) sweep-line
-- over int_311_cases (in-window openings + pre-window open carry-in), keyed by
-- (snapshot_date, geo_id, tenant_id) at block_cnn = NULL grain.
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
bounds as (
    select
        w.win_start as min_d,
        case when h.cnt > 0 then w.win_end else null end as max_d
    from window_cfg w
    cross join has_any h
),
days as (
    select ts.date_day as snapshot_date
    from {{ ref('dim_time_spine') }} ts
    cross join bounds b
    where b.max_d is not null
      and ts.date_day >= b.min_d
      and ts.date_day <= b.max_d
),
-- Include in-window cases plus pre-window carry-in cases still open on or after win_start
-- (clamping carry-in open event to win_start so day-1 starts at the true opening balance).
valid_cases as (
    select
        case
            when c.opened_date < b.min_d then b.min_d
            else c.opened_date
        end as effective_opened_date,
        c.closed_date as closed_date,
        c.neighborhood_id as neighborhood_id,
        c.precinct_id as precinct_id,
        c.supervisor_district_num as supervisor_district_num,
        c.tenant_id as tenant_id
    from {{ ref('int_311_cases') }} c
    cross join bounds b
    where b.max_d is not null
      and c.opened_date is not null
      and (c.closed_date is null or c.closed_date >= c.opened_date)
      and (c.opened_date >= b.min_d or c.closed_date is null or c.closed_date >= b.min_d)
),
deltas as (
    select
        effective_opened_date as event_date,
        neighborhood_id,
        precinct_id,
        supervisor_district_num,
        tenant_id,
        cast(count(*) as bigint) as net_delta
    from valid_cases
    group by 1, 2, 3, 4, 5
    union all
    select
        closed_date as event_date,
        neighborhood_id,
        precinct_id,
        supervisor_district_num,
        tenant_id,
        -cast(count(*) as bigint) as net_delta
    from valid_cases
    where closed_date is not null
    group by 1, 2, 3, 4, 5
),
daily_deltas as (
    select
        event_date,
        neighborhood_id,
        precinct_id,
        supervisor_district_num,
        tenant_id,
        sum(net_delta) as net_delta
    from deltas
    group by 1, 2, 3, 4, 5
),
groups as (
    select distinct
        neighborhood_id,
        precinct_id,
        supervisor_district_num,
        tenant_id
    from valid_cases
),
grid as (
    select
        d.snapshot_date as snapshot_date,
        g.neighborhood_id as neighborhood_id,
        g.precinct_id as precinct_id,
        g.supervisor_district_num as supervisor_district_num,
        g.tenant_id as tenant_id,
        coalesce(dd.net_delta, 0) as net_delta
    from days d
    cross join groups g
    left join daily_deltas dd
        on dd.event_date = d.snapshot_date
       and coalesce(dd.neighborhood_id, '__NULL__') = coalesce(g.neighborhood_id, '__NULL__')
       and coalesce(dd.precinct_id, '__NULL__') = coalesce(g.precinct_id, '__NULL__')
       and coalesce(dd.supervisor_district_num, -1) = coalesce(g.supervisor_district_num, -1)
       and dd.tenant_id = g.tenant_id
),
running as (
    select
        snapshot_date,
        {{ null_int() }} as block_cnn,
        neighborhood_id,
        precinct_id,
        supervisor_district_num,
        tenant_id,
        sum(net_delta) over (
            partition by
                coalesce(neighborhood_id, '__NULL__'),
                coalesce(precinct_id, '__NULL__'),
                coalesce(supervisor_district_num, -1),
                tenant_id
            order by snapshot_date
            rows between unbounded preceding and current row
        ) as open_case_backlog_count
    from grid
),
with_geo as (
    select
        r.snapshot_date as snapshot_date,
        w.weather_date as weather_date,
        r.block_cnn as block_cnn,
        r.neighborhood_id as neighborhood_id,
        r.precinct_id as precinct_id,
        r.supervisor_district_num as supervisor_district_num,
        {{ geo_surrogate_id('r.block_cnn', 'r.neighborhood_id', 'r.precinct_id', 'r.supervisor_district_num') }} as geo_id,
        r.tenant_id as tenant_id,
        r.open_case_backlog_count as open_case_backlog_count
    from running r
    left join {{ ref('dim_weather_daily') }} w
        on r.snapshot_date = w.weather_date
)

select
    concat({{ to_str('snapshot_date') }}, '|', geo_id, '|', tenant_id) as backlog_snapshot_key,
    snapshot_date,
    weather_date,
    block_cnn,
    neighborhood_id,
    precinct_id,
    supervisor_district_num,
    geo_id,
    tenant_id,
    open_case_backlog_count
from with_geo
