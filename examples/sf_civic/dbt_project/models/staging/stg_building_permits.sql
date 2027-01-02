{{ config(materialized='view') }}

with base as (
    select
        {{ norm_str('record_id') }} as permit_record_id,
        {{ norm_str('permit_number') }} as permit_number,
        {{ norm_str('permit_type') }} as permit_type_code,
        {{ norm_str('permit_type_definition') }} as permit_type_desc,
        lower({{ norm_str('status') }}) as permit_status,
        {{ to_dt('status_date') }} as status_date,
        {{ to_dt('filed_date') }} as filed_date,
        {{ to_dt('approved_date') }} as approved_date,
        {{ to_dt('issued_date') }} as issued_date,
        {{ to_dt('last_permit_activity_date') }} as last_activity_date,
        {{ to_dec('estimated_cost', 18, 2) }} as estimated_cost_usd,
        {{ to_dec('revised_cost', 18, 2) }} as revised_cost_usd,
        {{ norm_str('existing_use') }} as existing_use,
        {{ norm_str('proposed_use') }} as proposed_use,
        {{ to_int('existing_units') }} as existing_units,
        {{ to_int('proposed_units') }} as proposed_units,
        {{ norm_upper('adu') }} as adu_flag,
        {{ norm_upper('street_number') }} as street_number,
        {{ norm_upper('street_name') }} as street_name,
        case {{ norm_upper('street_suffix') }}
            when 'AV' then 'AVE'
            when 'BL' then 'BLVD'
            when 'WY' then 'WAY'
            when 'TR' then 'TER'
            when 'CR' then 'CIR'
            when 'HY' then 'HWY'
            when 'PZ' then 'PLZ'
            when 'AL' then 'ALY'
            when 'CT' then 'CT'
            when 'DR' then 'DR'
            when 'PL' then 'PL'
            when 'RD' then 'RD'
            when 'LN' then 'LN'
            when 'ST' then 'ST'
            else {{ norm_upper('street_suffix') }}
        end as street_suffix_usps,
        {{ norm_str('block') }} as assessor_block,
        {{ norm_str('lot') }} as assessor_lot,
        {{ property_parcel_part('block', 4) }} || {{ property_parcel_part('lot', 3) }} as parcel_number,
        {{ norm_neighborhood('neighborhoods_analysis_boundaries') }} as neighborhood_name,
        nullif({{ to_int('supervisor_district') }}, 0) as supervisor_district_num,
        {{ norm_str('zipcode') }} as zip_code,
        {{ to_dbl('latitude') }} as latitude,
        {{ to_dbl('longitude') }} as longitude
    from {{ source('sf_civic_raw', 'raw_building_permits') }}
    where {{ norm_str('record_id') }} is not null
      and {{ to_dt('filed_date') }} is not null
)

select
    permit_record_id,
    permit_number,
    permit_type_code,
    permit_type_desc,
    permit_status,
    status_date,
    filed_date,
    approved_date,
    issued_date,
    last_activity_date,
    estimated_cost_usd,
    revised_cost_usd,
    existing_use,
    proposed_use,
    existing_units,
    proposed_units,
    adu_flag,
    nullif(
        trim(replace(concat(
            coalesce(street_number, ''), ' ',
            coalesce(street_name, ''), ' ',
            coalesce(street_suffix_usps, '')
        ), '  ', ' ')),
        ''
    ) as normalized_address,
    assessor_block,
    assessor_lot,
    {{ parcel_normalize('parcel_number') }} as parcel_number,
    neighborhood_name,
    supervisor_district_num,
    zip_code,
    latitude,
    longitude
from base
