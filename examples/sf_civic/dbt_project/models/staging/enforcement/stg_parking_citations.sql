{{ config(materialized='view') }}

-- The citation number is cut to its last two characters at download, so rows are numbered like the other keyless sources.
with src as (
    select
        {{ norm_str('citation_suffix') }} as r_citation_suffix,
        {{ norm_str('citation_issued_datetime') }} as r_citation_issued_datetime,
        {{ norm_str('violation') }} as r_violation,
        {{ norm_str('violation_desc') }} as r_violation_desc,
        {{ norm_str('block_start') }} as r_block_start,
        {{ norm_str('street_side') }} as r_street_side,
        {{ norm_str('street_name') }} as r_street_name,
        {{ norm_str('vehicle_plate_state') }} as r_vehicle_plate_state,
        {{ norm_str('fine_amount') }} as r_fine_amount,
        {{ norm_str('analysis_neighborhood') }} as r_analysis_neighborhood,
        {{ norm_str('supervisor_districts') }} as r_supervisor_districts,
        {{ norm_str('latitude') }} as r_latitude,
        {{ norm_str('longitude') }} as r_longitude
    from {{ source('sf_civic_raw', 'raw_parking_citations') }}
),
numbered as (
    select
        r_citation_suffix,
        r_citation_issued_datetime,
        r_violation,
        r_violation_desc,
        r_block_start,
        r_street_side,
        r_street_name,
        r_vehicle_plate_state,
        r_fine_amount,
        r_analysis_neighborhood,
        r_supervisor_districts,
        r_latitude,
        r_longitude,
        row_number() over (
            partition by r_citation_suffix, r_citation_issued_datetime, r_violation, r_violation_desc, r_block_start, r_street_side, r_street_name, r_vehicle_plate_state, r_fine_amount, r_analysis_neighborhood, r_supervisor_districts, r_latitude, r_longitude
            order by r_citation_issued_datetime
        ) as duplicate_seq
    from src
)

select
    {{ enforcement_row_id(['r_citation_suffix', 'r_citation_issued_datetime', 'r_violation', 'r_violation_desc', 'r_block_start', 'r_street_side', 'r_street_name', 'r_vehicle_plate_state', 'r_fine_amount', 'r_analysis_neighborhood', 'r_supervisor_districts', 'r_latitude', 'r_longitude'], 'duplicate_seq') }} as citation_id,
    duplicate_seq,
    r_citation_suffix as citation_suffix,
    {{ to_ts('r_citation_issued_datetime') }} as issued_ts,
    {{ to_dt('r_citation_issued_datetime') }} as issued_date,
    {{ to_int("substr(r_citation_issued_datetime, 12, 2)") }} as issued_local_hour,
    r_violation as violation_code,
    upper(r_violation_desc) as violation_desc,
    {{ to_int('r_block_start') }} as block_start,
    r_street_side as street_side,
    {{ enforcement_street_name('upper(r_street_name)') }} as street_name,
    upper(r_vehicle_plate_state) as plate_state,
    {{ to_dec('r_fine_amount', 18, 2) }} as fine_amount_usd,
    {{ norm_neighborhood('r_analysis_neighborhood') }} as neighborhood_name,
    nullif({{ to_int('r_supervisor_districts') }}, 0) as district_num,
    {{ to_dbl('r_latitude') }} as latitude,
    {{ to_dbl('r_longitude') }} as longitude
from numbered
where upper(r_citation_suffix) not like '%T'
  and {{ to_dt('r_citation_issued_datetime') }} is not null
