{{ config(materialized='view') }}

with src as (
    select
        {{ norm_str('complaint_number') }} as r_complaint_number,
        {{ norm_str('item_sequence_number') }} as r_item_sequence_number,
        {{ norm_str('date_filed') }} as r_date_filed,
        {{ norm_str('status') }} as r_status,
        {{ norm_str('receiving_division') }} as r_receiving_division,
        {{ norm_str('assigned_division') }} as r_assigned_division,
        {{ norm_str('nov_category_description') }} as r_nov_category_description,
        {{ norm_str('work_without_permit') }} as r_work_without_permit,
        {{ norm_str('additional_work_beyond_permit') }} as r_additional_work_beyond_permit,
        {{ norm_str('expired_permit') }} as r_expired_permit,
        {{ norm_str('cancelled_permit') }} as r_cancelled_permit,
        {{ norm_str('unsafe_building') }} as r_unsafe_building,
        {{ norm_str('neighborhoods_analysis_boundaries') }} as r_neighborhoods_analysis_boundaries,
        {{ norm_str('supervisor_district') }} as r_supervisor_district,
        {{ norm_str('zipcode') }} as r_zipcode
    from {{ source('sf_civic_raw', 'raw_dbi_violations') }}
),
numbered as (
    select
        r_complaint_number,
        r_item_sequence_number,
        r_date_filed,
        r_status,
        r_receiving_division,
        r_assigned_division,
        r_nov_category_description,
        r_work_without_permit,
        r_additional_work_beyond_permit,
        r_expired_permit,
        r_cancelled_permit,
        r_unsafe_building,
        r_neighborhoods_analysis_boundaries,
        r_supervisor_district,
        r_zipcode,
        row_number() over (
            partition by r_complaint_number, r_item_sequence_number, r_date_filed, r_status, r_receiving_division, r_assigned_division, r_nov_category_description, r_work_without_permit, r_additional_work_beyond_permit, r_expired_permit, r_cancelled_permit, r_unsafe_building, r_neighborhoods_analysis_boundaries, r_supervisor_district, r_zipcode
            order by r_complaint_number
        ) as duplicate_seq
    from src
)

select
    {{ enforcement_row_id(['r_complaint_number', 'r_item_sequence_number', 'r_date_filed', 'r_status', 'r_receiving_division', 'r_assigned_division', 'r_nov_category_description', 'r_work_without_permit', 'r_additional_work_beyond_permit', 'r_expired_permit', 'r_cancelled_permit', 'r_unsafe_building', 'r_neighborhoods_analysis_boundaries', 'r_supervisor_district', 'r_zipcode'], 'duplicate_seq') }} as violation_id,
    duplicate_seq,
    r_complaint_number as complaint_number,
    r_item_sequence_number as item_sequence_number,
    {{ to_dt('r_date_filed') }} as complaint_filed_date,
    lower(r_status) as violation_status,
    r_receiving_division as receiving_division,
    r_assigned_division as assigned_division,
    lower(r_nov_category_description) as notice_category,
    {{ to_bool_flag('r_work_without_permit') }} as is_work_without_permit,
    {{ to_bool_flag('r_additional_work_beyond_permit') }} as is_work_beyond_permit,
    {{ to_bool_flag('r_expired_permit') }} as is_expired_permit,
    {{ to_bool_flag('r_cancelled_permit') }} as is_cancelled_permit,
    {{ to_bool_flag('r_unsafe_building') }} as is_unsafe_building
from numbered
where r_complaint_number is not null
  and {{ to_dt('r_date_filed') }} is not null
