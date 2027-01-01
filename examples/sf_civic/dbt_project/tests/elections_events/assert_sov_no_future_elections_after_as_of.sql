select 'fct_sov_district_results' as model_name, sov_district_id
from {{ ref('fct_sov_district_results') }}
where certified_date is null or certified_date <= election_date or certified_date > {{ sf_civic_as_of_cutoff() }}
union all
-- A district known only from a later election must not appear either.
select 'dim_sov_districts' as model_name, d.sov_district_id as sov_district_id
from {{ ref('dim_sov_districts') }} d
left join (select distinct sov_district_id from {{ ref('fct_sov_district_results') }}) f
    on d.sov_district_id = f.sov_district_id
where f.sov_district_id is null
  and d.precinct_count is null
