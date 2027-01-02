{{ config(materialized='incremental', unique_key='inspection_id') }}

-- Codes 500 (batch auto close), 800 and 802 (audit rows) are not site visits.
with src as (
    select
        inspection_id,
        reference_number,
        reference_number_type,
        parcel_number,
        eas_base_id,
        inspection_code,
        inspection_description,
        result,
        am_pm,
        scheduled_date,
        rescheduled_date,
        appointment_date,
        request_date,
        request_taken_date,
        zip_code,
        neighborhood_name,
        district_num,
        latitude,
        longitude
    from {{ ref('stg_building_inspections') }}
),
{{ enforcement_locate('src', ['inspection_id', 'reference_number', 'reference_number_type', 'parcel_number', 'eas_base_id', 'inspection_code', 'inspection_description', 'result', 'am_pm', 'scheduled_date', 'rescheduled_date', 'appointment_date', 'request_date', 'request_taken_date', 'zip_code', 'neighborhood_name', 'district_num', 'latitude', 'longitude']) }},
{{ permit_links('located', "case when reference_number_type = 'permit' then reference_number end", 'parcel_number') }}

select
    l.inspection_id as inspection_id,
    l.reference_number as reference_number,
    l.reference_number_type as reference_number_type,
    l.parcel_number as parcel_number,
    l.eas_base_id as eas_base_id,
    l.inspection_code as inspection_code,
    l.inspection_description as inspection_description,
    l.result as result,
    l.am_pm as am_pm,
    l.scheduled_date as scheduled_date,
    l.rescheduled_date as rescheduled_date,
    l.appointment_date as appointment_date,
    l.request_date as request_date,
    l.request_taken_date as request_taken_date,
    l.zip_code as zip_code,
    l.latitude as latitude,
    l.longitude as longitude,
    w.weather_date as weather_date,
    case when l.reference_number_type = 'permit' then l.reference_number end as permit_number,
    case when l.reference_number_type = 'complaint' then l.reference_number end as complaint_number,
    pl.permit_record_id as permit_record_id,
    c.loaded_complaint_number as linked_complaint_number,
    {{ bool_flag("coalesce(l.inspection_code, '') not in ('500', '800', '802')") }} as is_site_visit,
    {{ bool_flag("coalesce(l.result, '') = 'PASSED'") }} as is_passed,
    {{ bool_flag("coalesce(l.result, '') = 'FAILED'") }} as is_failed,
    l.block_cnn as block_cnn,
    l.block_source as block_source,
    l.neighborhood_id as neighborhood_id,
    l.precinct_id as precinct_id,
    l.supervisor_district_num as supervisor_district_num,
    {{ enforcement_geo_id() }} as geo_id,
    l.tenant_id as tenant_id
from located l
left join {{ ref('dim_weather_daily') }} w
    on l.appointment_date = w.weather_date
left join permit_links pl
    on case when l.reference_number_type = 'permit' then l.reference_number end = pl.permit_number
   and l.tenant_id = pl.tenant_id
   and coalesce(l.parcel_number, '') = pl.parcel_key
left join (
    select complaint_number as loaded_complaint_number, tenant_id as complaint_tenant_id
    from {{ ref('int_dbi_complaints') }}
) c
    on case when l.reference_number_type = 'complaint' then l.reference_number end = c.loaded_complaint_number
   and l.tenant_id = c.complaint_tenant_id
