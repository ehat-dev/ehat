-- Dated sources must stay inside the preset window; a monthly row is dated the 1st of a month the window touches.
-- With an as-of date, a monthly row needs a finished month.
select 'sfo_passengers' as fact_name, activity_month as out_of_window_date
from {{ ref('fct_sfo_passengers') }}
where activity_month < {{ trunc_month(to_dt("'" ~ var('sf_civic_window_start') ~ "'")) }}
   or activity_month > {{ to_dt("'" ~ var('sf_civic_window_end') ~ "'") }}
   or not ({{ environment_month_has_ended('activity_month') }})
union all
select 'sfo_landings', activity_month
from {{ ref('fct_sfo_landings') }}
where activity_month < {{ trunc_month(to_dt("'" ~ var('sf_civic_window_start') ~ "'")) }}
   or activity_month > {{ to_dt("'" ~ var('sf_civic_window_end') ~ "'") }}
   or not ({{ environment_month_has_ended('activity_month') }})
