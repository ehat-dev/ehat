-- Pools need 10 people: they gather job groups of at most 4, so a pool of 10 cannot be one or two groups.
-- Outside the pools a row is one job, so each person in it is one assignment.
select compensation_group_id, headcount
from {{ ref('stg_employee_compensation_agg') }}
where headcount is null
   or headcount < 5
   or source_row_count < headcount
   or (job_code = 'SUPPRESSED' and headcount < 10)
   or job_assignment_count is null
   or job_assignment_count < headcount
   or job_assignment_count > source_row_count
   or (job_code <> 'SUPPRESSED' and job_assignment_count <> headcount)
