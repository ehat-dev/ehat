-- A complaint is open, ended with a duration, or ended before it was filed; the 90-day flags follow from that.
select complaint_number
from {{ ref('fct_dbi_complaints') }}
where (is_open = 1 and (end_date is not null or days_to_end is not null or is_ended_within_90d = 1))
   or (is_open = 0 and end_date is null)
   or (is_open = 0 and days_to_end is null and (end_date >= date_filed or has_90d_followup = 1))
   or days_to_end < 0
   or (is_ended_within_90d = 1 and (has_90d_followup = 0 or days_to_end > 90))
   or (is_ended_within_90d = 0 and has_90d_followup = 1 and days_to_end <= 90)
