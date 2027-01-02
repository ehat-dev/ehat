-- Every day of the window, for each tenant and division: backlog equals complaints filed by that day less those ended by
-- it. Days come from the calendar, so a missing row fails too, also where the count is 0. Complaints that end before
-- they are filed were never open.
with days as (
    select date_day as snapshot_date
    from {{ ref('dim_time_spine') }}
    where date_day >= {{ to_dt("'" ~ var('sf_civic_window_start') ~ "'") }}
      and date_day <= {{ sf_civic_backlog_window_end() }}
),
complaints as (
    select tenant_id, receiving_division, date_filed, case when end_date < date_filed then date_filed else end_date end as end_date
    from {{ ref('fct_dbi_complaints') }}
),
expected as (
    select
        d.snapshot_date as snapshot_date,
        c.tenant_id as tenant_id,
        c.receiving_division as receiving_division,
        sum(case when c.date_filed <= d.snapshot_date then 1 else 0 end) as filed,
        sum(case when c.end_date <= d.snapshot_date then 1 else 0 end) as ended
    from days d
    cross join complaints c
    group by d.snapshot_date, c.tenant_id, c.receiving_division
)
select e.snapshot_date, e.tenant_id, e.receiving_division, e.filed, e.ended, a.open_complaint_count
from expected e
full outer join {{ ref('fct_dbi_complaint_backlog_daily') }} a
    on e.snapshot_date = a.snapshot_date
   and e.tenant_id = a.tenant_id
   and e.receiving_division = a.receiving_division
where e.snapshot_date is null
   or a.snapshot_date is null
   or a.open_complaint_count <> e.filed - e.ended
