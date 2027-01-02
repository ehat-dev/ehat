-- data_as_of is a single publication date for this snapshot. Even a later replay cannot add follow-up.
with snapshot as (
    select min(source_as_of_date) as first_date, max(source_as_of_date) as last_date,
           count(*) - count(source_as_of_date) as missing_dates
    from {{ ref('stg_dbi_complaints') }}
)
select c.complaint_number
from {{ ref('fct_dbi_complaints') }} c cross join snapshot s
where s.first_date <> s.last_date or s.missing_dates > 0
   or (c.has_90d_followup = 1 and (
       {{ add_days('c.date_filed', 90) }} > s.last_date
       or {{ add_days('c.date_filed', 90) }} > {{ sf_civic_as_of_cutoff() }}
   ))
