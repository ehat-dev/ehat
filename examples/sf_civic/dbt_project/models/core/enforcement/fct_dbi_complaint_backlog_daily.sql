{{ config(materialized='incremental', unique_key='backlog_row_id') }}

-- Open complaints at the end of each day, counting only complaints filed inside the loaded window. Every tenant and
-- division has a row for every day, with 0 when nothing is open: the metric reads the last day it finds.
with days as (
    select date_day as snapshot_date
    from {{ ref('dim_time_spine') }}
    where date_day >= {{ to_dt("'" ~ var('sf_civic_window_start') ~ "'") }}
      and date_day <= {{ sf_civic_backlog_window_end() }}
)

select
    concat({{ to_str('d.snapshot_date') }}, '|', c.tenant_id, '|', coalesce(c.receiving_division, '')) as backlog_row_id,
    d.snapshot_date as snapshot_date,
    c.tenant_id as tenant_id,
    c.receiving_division as receiving_division,
    count(case when c.date_filed <= d.snapshot_date
                and (c.end_date is null or c.end_date > d.snapshot_date) then 1 end) as open_complaint_count,
    'DBI' as department_code
from days d
cross join {{ ref('int_dbi_complaints') }} c
group by d.snapshot_date, c.tenant_id, c.receiving_division
