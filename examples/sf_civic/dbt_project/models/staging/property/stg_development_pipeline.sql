{{ config(materialized='view') }}

-- One overwritten snapshot without history, so with --as-of it is either fully known or empty.
-- The publisher refreshes the table each quarter and describes the end of the quarter before. It is known from the day it was
-- published, not from the quarter end it describes.
with snapshot as (
    select
        max({{ to_dt('published_at') }}) as published_date,
        {{ property_prior_quarter_end('max(' ~ to_dt('published_at') ~ ')') }} as snapshot_date
    from {{ source('sf_civic_raw', 'raw_development_pipeline') }}
)

select
    {{ norm_str('project_key') }} as project_key,
    {{ norm_str('case_no') }} as case_no,
    {{ norm_str('bpa_no') }} as permit_number,
    {{ parcel_normalize('blklot') }} as parcel_number,
    case when {{ norm_str('current_status') }} = 'BP BP Issued' then 'BP Issued' else {{ norm_str('current_status') }} end as pipeline_status,
    {{ property_known_date(to_dt('current_status_date')) }} as status_date,
    {{ property_known_date(to_dt('approved_date_planning')) }} as planning_approved_date,
    {# A blank flag stays null: unknown is not false #}
    case when {{ norm_str('has_approved_entitlement') }} is null then null else {{ to_bool_flag('has_approved_entitlement') }} end as has_approved_entitlement,
    {{ to_int('net_pipeline_units') }} as net_pipeline_units,
    {{ to_int('new_pipeline_units') }} as new_pipeline_units,
    {{ to_int('proposed_units') }} as proposed_units,
    {{ to_int('completed_new_units') }} as completed_new_units,
    {{ to_int('pipeline_affordable_units') }} as affordable_units,
    case when {{ norm_str('adu') }} is null then null else {{ to_bool_flag('adu') }} end as is_adu,
    case when {{ norm_str('state_density') }} is null then null else {{ to_bool_flag('state_density') }} end as is_state_density_bonus,
    {{ to_int('has_development_agreement') }} as has_development_agreement,
    {{ to_int('non_residential_net_gsf') }} as non_residential_net_sqft,
    {{ norm_str('zoning_district') }} as zoning_district,
    {# The publisher writes " - " where the official neighborhood name has "/" #}
    {{ norm_neighborhood("replace(" ~ norm_str('nhood41') ~ ", ' - ', '/')") }} as neighborhood_name,
    nullif({{ to_int('sd22') }}, 0) as supervisor_district_num,
    {{ to_dbl('latitude') }} as latitude,
    {{ to_dbl('longitude') }} as longitude,
    n.snapshot_date as snapshot_date
from {{ source('sf_civic_raw', 'raw_development_pipeline') }} r
cross join snapshot n
where {{ norm_str('project_key') }} is not null
  and {{ property_is_known('n.published_date') }}
