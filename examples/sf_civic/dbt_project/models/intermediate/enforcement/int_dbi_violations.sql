{{ config(materialized='incremental', unique_key='violation_id') }}

-- Cited items take location, tenant and notice date from their parent complaint. Items have no date of their own: with
-- sf_civic_as_of only those whose complaint has a first notice dated by that day are kept.
select
    v.violation_id as violation_id,
    v.complaint_number as complaint_number,
    v.item_sequence_number as item_sequence_number,
    v.complaint_filed_date as complaint_filed_date,
    c.first_notice_date as notice_date,
    {{ enforcement_undated('v.violation_status') }} as violation_status,
    v.receiving_division as receiving_division,
    v.assigned_division as assigned_division,
    v.notice_category as notice_category,
    v.is_work_without_permit as is_work_without_permit,
    v.is_work_beyond_permit as is_work_beyond_permit,
    v.is_expired_permit as is_expired_permit,
    v.is_cancelled_permit as is_cancelled_permit,
    v.is_unsafe_building as is_unsafe_building,
    c.parcel_number as parcel_number,
    c.block_cnn as block_cnn,
    c.neighborhood_id as neighborhood_id,
    c.precinct_id as precinct_id,
    c.supervisor_district_num as supervisor_district_num,
    {{ geo_surrogate_id('c.block_cnn', 'c.neighborhood_id', 'c.precinct_id', 'c.supervisor_district_num') }} as geo_id,
    coalesce(c.tenant_id, 'tenant_sf_citywide') as tenant_id
from {{ ref('stg_dbi_violations') }} v
left join {{ ref('int_dbi_complaints') }} c
    on v.complaint_number = c.complaint_number
{%- if var('sf_civic_as_of', '') %}
where c.first_notice_date is not null
{%- endif %}
