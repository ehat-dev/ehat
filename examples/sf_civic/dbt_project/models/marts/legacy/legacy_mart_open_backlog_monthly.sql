{{ config(materialized='table') }}

-- Legacy Mart #4 (Tests semi-additive month-end snapshots — summable across neighborhoods, NOT across days):
-- Month-end 311 open backlog paired with point-in-time active SCD2 registered businesses.
-- Unions keys across backlog & active businesses so neighborhoods with 0 open cases still report active businesses.
with window_cfg as (
    select
        {{ to_dt("'" ~ var('sf_civic_window_start') ~ "'") }} as win_start,
        case
            when {{ to_dt("'" ~ var('sf_civic_as_of') ~ "'") }} is not null
             and {{ to_dt("'" ~ var('sf_civic_as_of') ~ "'") }} < {{ to_dt("'" ~ var('sf_civic_window_end') ~ "'") }}
            then {{ to_dt("'" ~ var('sf_civic_as_of') ~ "'") }}
            else {{ to_dt("'" ~ var('sf_civic_window_end') ~ "'") }}
        end as win_end
),
month_ends as (
    select
        {{ trunc_month('ts.date_day') }} as metric_month,
        max(ts.date_day) as month_end_date
    from {{ ref('dim_time_spine') }} ts
    cross join window_cfg w
    where ts.date_day >= w.win_start
      and ts.date_day <= w.win_end
    group by 1
),
geo as (
    select
        g.geo_id as geo_id,
        nh.neighborhood_id as neighborhood_id,
        coalesce(nh.neighborhood_name, 'Unknown') as neighborhood_name
    from {{ ref('dim_geo_hierarchy') }} g
    left join {{ ref('dim_neighborhoods') }} nh
        on g.neighborhood_id = nh.neighborhood_id
),
backlog_me as (
    select
        me.metric_month as metric_month,
        me.month_end_date as month_end_date,
        g.neighborhood_id as neighborhood_id,
        coalesce(g.neighborhood_name, 'Unknown') as neighborhood_name,
        b.tenant_id as tenant_id,
        sum(b.open_case_backlog_count) as ending_open_311_cases
    from month_ends me
    inner join {{ ref('fct_311_open_backlog') }} b
        on b.snapshot_date = me.month_end_date
    left join geo g
        on b.geo_id = g.geo_id
    group by 1, 2, 3, 4, 5
    having sum(b.open_case_backlog_count) > 0
),
active_biz_me as (
    select
        me.metric_month as metric_month,
        me.month_end_date as month_end_date,
        g.neighborhood_id as neighborhood_id,
        coalesce(g.neighborhood_name, 'Unknown') as neighborhood_name,
        z.tenant_id as tenant_id,
        count(*) as ending_active_businesses
    from month_ends me
    inner join {{ ref('dim_businesses_scd2') }} z
        on (z.valid_from_date is null or z.valid_from_date <= me.month_end_date)
       and (z.valid_to_date is null or z.valid_to_date > me.month_end_date)
       and (z.valid_to_date is not null or z.is_admin_closed = 0)
    left join geo g
        on z.geo_id = g.geo_id
    group by 1, 2, 3, 4, 5
),
keys as (
    select metric_month, month_end_date, neighborhood_id, neighborhood_name, tenant_id from backlog_me
    union distinct
    select metric_month, month_end_date, neighborhood_id, neighborhood_name, tenant_id from active_biz_me
)

select
    k.metric_month as metric_month,
    k.month_end_date as month_end_date,
    k.neighborhood_id as neighborhood_id,
    k.neighborhood_name as neighborhood_name,
    k.tenant_id as tenant_id,
    coalesce(bm.ending_open_311_cases, 0) as ending_open_311_cases,
    coalesce(ab.ending_active_businesses, 0) as ending_active_businesses
from keys k
left join backlog_me bm
    on k.metric_month = bm.metric_month
   and k.neighborhood_name = bm.neighborhood_name
   and k.tenant_id = bm.tenant_id
left join active_biz_me ab
    on k.metric_month = ab.metric_month
   and k.neighborhood_name = ab.neighborhood_name
   and k.tenant_id = ab.tenant_id
