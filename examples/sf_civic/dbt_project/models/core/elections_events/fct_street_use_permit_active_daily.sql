{{ config(materialized='incremental', unique_key='active_day_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- Approved permit segments per loaded day of their scheduled period, cut at the window end. Permits that started
-- before the window are not in the raw data, so the series climbs from near zero at the window start.
-- Every group that is in force at least once has a row on every loaded day, so an expired group reads 0 at a period
-- end instead of carrying its last positive day forward.
with days as (
    select date_day
    from {{ ref('dim_time_spine') }}
    where date_day >= {{ to_dt("'" ~ var('sf_civic_window_start') ~ "'") }}
      and date_day <= {{ sf_civic_backlog_window_end() }}
),
permits as (
    select
        p.permit_segment_id as permit_segment_id,
        p.permit_start_date as permit_start_date,
        p.permit_end_date as permit_end_date,
        p.permit_category as permit_category,
        p.neighborhood_id as neighborhood_id,
        p.tenant_id as tenant_id,
        -- A scheduled end after the as-of date is masked; the permit is still in force up to that date.
        case when p.is_end_date_after_as_of = 1 then {{ sf_civic_backlog_window_end() }} else p.permit_end_date end as active_until
    from {{ ref('int_street_use_permits') }} p
    where p.is_approved = 1
),
{% if target.type == 'clickhouse' -%}
exploded as (
    select
        addDays(permit_start_date, toInt32(day_offset)) as date_day,
        permit_category,
        neighborhood_id,
        tenant_id
    from (
        select *
        from permits
        where active_until >= permit_start_date
    ) p
    array join range(toUInt32(dateDiff('day', permit_start_date, least(active_until, {{ sf_civic_backlog_window_end() }})) + 1)) as day_offset
),
in_force as (
    select e.date_day as date_day, e.permit_category as permit_category, e.neighborhood_id as neighborhood_id, e.tenant_id as tenant_id
    from exploded e
    inner join days d on e.date_day = d.date_day
)
{%- else -%}
in_force as (
    select d.date_day as date_day, p.permit_category as permit_category, p.neighborhood_id as neighborhood_id, p.tenant_id as tenant_id
    from permits p
    inner join days d
        on d.date_day >= p.permit_start_date
       and d.date_day <= p.active_until
)
{%- endif %},
permit_groups as (
    select distinct permit_category, neighborhood_id, tenant_id
    from in_force
),
grid as (
    select date_day, permit_category, neighborhood_id, tenant_id, 1 as in_force_flag
    from in_force
    union all
    select d.date_day, g.permit_category, g.neighborhood_id, g.tenant_id, {{ null_int() }} as in_force_flag
    from days d
    cross join permit_groups g
),
grouped as (
    select
        date_day,
        permit_category,
        neighborhood_id,
        tenant_id,
        count(in_force_flag) as active_permit_block_count
    from grid
    group by date_day, permit_category, neighborhood_id, tenant_id
)

select
    {{ md5_hex("concat(" ~ to_str('date_day') ~ ", '|', permit_category, '|', coalesce(neighborhood_id, ''), '|', tenant_id)") }} as active_day_id,
    date_day,
    permit_category,
    {{ geo_surrogate_id(null_str(), 'neighborhood_id', null_str(), null_int()) }} as geo_id,
    tenant_id,
    active_permit_block_count,
    'DPW' as department_code
from grouped
