-- A violation row's date is its complaint's filing date, not the notice date.
select v.violation_id
from {{ ref('fct_dbi_violations') }} v
inner join {{ ref('fct_dbi_complaints') }} c
    on v.complaint_number = c.complaint_number
where v.complaint_filed_date <> c.date_filed
