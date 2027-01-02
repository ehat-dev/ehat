-- A masked scheduled end keeps a permit active through the cutoff. Check the
-- flag against the original date, before the fact replaces that date with NULL.
select 'fct_street_use_permits' as model_name, p.permit_start_date as fact_date
from {{ ref('fct_street_use_permits') }} p
left join {{ ref('stg_street_use_permits') }} s on p.permit_segment_id = s.permit_segment_id
where p.permit_start_date > {{ sf_civic_as_of_cutoff() }}
   or p.permit_end_date > {{ sf_civic_as_of_cutoff() }}
   or p.approved_date > {{ sf_civic_as_of_cutoff() }}
   or s.permit_segment_id is null
   or p.is_end_date_after_as_of is null
   or p.is_end_date_after_as_of <> case when s.permit_end_date > {{ sf_civic_as_of_cutoff() }} then 1 else 0 end
union all
select 'fct_street_use_permit_active_daily' as model_name, date_day as fact_date
from {{ ref('fct_street_use_permit_active_daily') }}
where date_day > {{ sf_civic_as_of_cutoff() }}
union all
select 'dim_ballot_propositions' as model_name, d.election_date as fact_date
from {{ ref('dim_ballot_propositions') }} d
left join {{ ref('stg_ballot_propositions') }} s on d.ballot_measure_id = {{ md5_hex('s.source_row_id') }}
where d.election_date > {{ sf_civic_as_of_cutoff() }}
   or s.published_date is null or s.published_date > {{ sf_civic_as_of_cutoff() }}
union all
select 'fct_earthquakes' as model_name, event_date as fact_date
from {{ ref('fct_earthquakes') }}
where event_date > {{ sf_civic_as_of_cutoff() }}
union all
select 'fct_seismic_days' as model_name, date_day as fact_date
from {{ ref('fct_seismic_days') }}
where date_day > {{ sf_civic_as_of_cutoff() }}
