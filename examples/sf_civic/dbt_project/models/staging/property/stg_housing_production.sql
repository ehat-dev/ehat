{{ config(materialized='view') }}

select
    {# Labels outside the permit-number format can name a site, so those rows are keyed by the portal's row id #}
    case when {{ property_matches(norm_str('project_key'), '^[0-9]{7,12}(S|_100%)?$') }} then {{ norm_str('project_key') }}
        else concat('unnumbered-', {{ norm_str('source_row_id') }}) end as completion_id,
    {{ parcel_normalize('blocklot') }} as parcel_number,
    {{ norm_str('permit_type') }} as permit_type,
    {{ property_known_date(to_dt('authorization_date')) }} as authorization_date,
    {{ property_known_date(to_dt('issued_date')) }} as issued_date,
    {{ to_dt('first_completion_date') }} as first_completion_date,
    {{ to_dt('latest_completion_date') }} as completion_date,
    {{ to_int('net_units') }} as net_units,
    {{ to_int('net_units_completed') }} as net_units_completed,
    {{ to_int('affordable_units') }} as affordable_units,
    {{ to_int('market_rate') }} as market_rate_units,
    {{ to_int('adu_legalization_units') }} as adu_units,
    case when {{ norm_str('affordable_is_estimate') }} is null then null else {{ to_bool_flag('affordable_is_estimate') }} end as is_affordable_estimate,
    {{ norm_str('project_affordability_type') }} as affordability_type,
    {{ norm_neighborhood('analysis_neighborhood') }} as neighborhood_name,
    nullif({{ to_int('supervisor_district') }}, 0) as supervisor_district_num
from {{ source('sf_civic_raw', 'raw_housing_production') }}
where {{ norm_str('source_row_id') }} is not null
  and {{ to_dt('latest_completion_date') }} is not null
  and {{ property_is_known(to_dt('latest_completion_date')) }}
