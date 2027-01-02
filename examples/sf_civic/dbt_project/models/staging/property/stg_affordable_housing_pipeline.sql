{{ config(materialized='view') }}

-- One overwritten snapshot without history, so with --as-of it is either fully known or empty.
with snapshot as (
    select max({{ to_dt('published_at') }}) as snapshot_date
    from {{ source('sf_civic_raw', 'raw_affordable_housing_pipeline') }}
)

select
    {{ norm_str('project_id') }} as project_id,
    {{ norm_str('project_status') }} as project_status,
    {{ norm_str('construction_status') }} as construction_status,
    {{ property_parcel_part('block', 4) }} as block,
    {{ property_parcel_part('lot', 3) }} as lot,
    {{ norm_str('planning_case_number') }} as planning_case_number,
    {{ norm_str('lead_agency') }} as lead_agency,
    {{ norm_str('general_housing_program') }} as housing_program,
    {{ norm_str('project_type') }} as project_type,
    {{ norm_str('housing_tenure') }} as housing_tenure,
    {{ property_known_date(to_dt('issuance_of_building_permit')) }} as building_permit_issued_date,
    {{ to_dt('estimated_construction_completion') }} as estimated_completion_date,
    {{ to_int('total_project_units') }} as total_units,
    {{ to_int('mohcd_affordable_units') }} as affordable_units,
    {{ to_int('family_units') }} as family_units,
    {{ to_int('senior_units') }} as senior_units,
    {{ to_int('homeless_units') }} as homeless_units,
    {{ to_int('_20_ami') }} as units_ami_20,
    {{ to_int('_30_ami') }} as units_ami_30,
    {{ to_int('_40_ami') }} as units_ami_40,
    {{ to_int('_50_ami') }} as units_ami_50,
    {{ to_int('_55_ami') }} as units_ami_55,
    {{ to_int('_60_ami') }} as units_ami_60,
    {{ to_int('_80_ami') }} as units_ami_80,
    {{ to_int('_90_ami') }} as units_ami_90,
    {{ to_int('_100_ami') }} as units_ami_100,
    {{ to_int('_105_ami') }} as units_ami_105,
    {{ to_int('_110_ami') }} as units_ami_110,
    {{ to_int('_120_ami') }} as units_ami_120,
    {{ to_int('_130_ami') }} as units_ami_130,
    {{ to_int('_150_ami') }} as units_ami_150,
    {{ to_int('ami_undeclared') }} as units_ami_undeclared,
    {{ norm_neighborhood('city_analysis_neighborhood') }} as neighborhood_name,
    nullif({{ to_int('supervisor_district') }}, 0) as supervisor_district_num,
    {{ to_dbl('latitude') }} as latitude,
    {{ to_dbl('longitude') }} as longitude,
    n.snapshot_date as snapshot_date
from {{ source('sf_civic_raw', 'raw_affordable_housing_pipeline') }} r
cross join snapshot n
where {{ norm_str('project_id') }} is not null
  and {{ property_is_known('n.snapshot_date') }}
