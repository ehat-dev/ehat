-- Statewide elections used the 2022 maps until the congressional map changed for the 2026-06-02 primary.
select result_id, election_date, district_type, district_vintage
from {{ ref('int_sov_district_results') }}
where district_vintage is null
   or district_vintage <> case
        when district_type = 'congressional' and election_date >= {{ to_dt("'2026-06-02'") }} then 2026
        else 2022
    end
