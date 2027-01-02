{{ config(materialized='incremental', unique_key='complaint_number') }}

-- One row per DBI complaint. The end date is coalesce(abated, closed); an end date before filing gives no duration.
-- Open complaints have no duration, so medians over ended ones flatter recent months. The 90-day flags compare fairly:
-- they cover only complaints whose first 90 days had passed when the publisher's copy was made (or by sf_civic_as_of).
-- With sf_civic_as_of, items count once the first notice is dated by that day; items with an undated notice are left out.
with items as (
    select complaint_number, count(*) as violation_item_count
    from {{ ref('stg_dbi_violations') }}
    group by complaint_number
),
observed as (
    -- A replay can shorten the publisher's observation window, never extend it.
    select
        case when max(source_as_of_date) > {{ sf_civic_as_of_cutoff() }}
            then {{ sf_civic_as_of_cutoff() }}
            else max(source_as_of_date) end as observed_date
    from {{ ref('stg_dbi_complaints') }}
),
src as (
    select
        c.complaint_number as complaint_number,
        c.date_filed as date_filed,
        {{ enforcement_known_date('c.first_notice_date') }} as first_notice_date,
        {{ enforcement_known_date('c.second_notice_date') }} as second_notice_date,
        {{ enforcement_known_date('c.final_warning_date') }} as final_warning_date,
        {{ enforcement_known_date('c.city_attorney_referral_date') }} as city_attorney_referral_date,
        {{ enforcement_known_date('c.director_hearing_date') }} as director_hearing_date,
        {{ enforcement_known_date('c.last_inspection_date') }} as last_inspection_date,
        {{ enforcement_known_date('c.abated_date') }} as abated_date,
        {{ enforcement_known_date('c.closed_date') }} as closed_date,
        c.parcel_number as parcel_number,
        {{ enforcement_undated('c.complaint_status') }} as complaint_status,
        {{ enforcement_undated('c.notice_type') }} as notice_type,
        c.receiving_division as receiving_division,
        c.assigned_division as assigned_division,
        c.zip_code as zip_code,
        c.neighborhood_name as neighborhood_name,
        c.district_num as district_num,
        c.latitude as latitude,
        c.longitude as longitude,
        {%- if var('sf_civic_as_of', '') %}
        case when {{ enforcement_known_date('c.first_notice_date') }} is not null then coalesce(i.violation_item_count, 0) else 0 end as violation_item_count
        {%- else %}
        coalesce(i.violation_item_count, 0) as violation_item_count
        {%- endif %}
    from {{ ref('stg_dbi_complaints') }} c
    left join items i
        on c.complaint_number = i.complaint_number
),
{{ enforcement_locate('src', ['complaint_number', 'date_filed', 'first_notice_date', 'second_notice_date', 'final_warning_date', 'city_attorney_referral_date', 'director_hearing_date', 'last_inspection_date', 'abated_date', 'closed_date', 'parcel_number', 'complaint_status', 'notice_type', 'receiving_division', 'assigned_division', 'zip_code', 'neighborhood_name', 'district_num', 'latitude', 'longitude', 'violation_item_count']) }}

{% set has90 = add_days('l.date_filed', 90) ~ " <= o.observed_date and coalesce(l.abated_date, l.closed_date, l.date_filed) >= l.date_filed" %}
select
    l.complaint_number as complaint_number,
    l.date_filed as date_filed,
    l.first_notice_date as first_notice_date,
    l.second_notice_date as second_notice_date,
    l.final_warning_date as final_warning_date,
    l.city_attorney_referral_date as city_attorney_referral_date,
    l.director_hearing_date as director_hearing_date,
    l.last_inspection_date as last_inspection_date,
    l.abated_date as abated_date,
    l.closed_date as closed_date,
    l.parcel_number as parcel_number,
    l.complaint_status as complaint_status,
    l.notice_type as notice_type,
    l.receiving_division as receiving_division,
    l.assigned_division as assigned_division,
    l.zip_code as zip_code,
    l.latitude as latitude,
    l.longitude as longitude,
    l.violation_item_count as violation_item_count,
    w.weather_date as weather_date,
    coalesce(l.abated_date, l.closed_date) as end_date,
    {{ bool_flag("coalesce(l.abated_date, l.closed_date) is null") }} as is_open,
    {{ bool_flag("l.violation_item_count > 0") }} as has_violation_notice,
    case when coalesce(l.abated_date, l.closed_date) >= l.date_filed
         then {{ enforcement_days_between('l.date_filed', 'coalesce(l.abated_date, l.closed_date)') }} end as days_to_end,
    {{ bool_flag(has90) }} as has_90d_followup,
    {{ bool_flag(has90 ~ " and coalesce(l.abated_date, l.closed_date) <= " ~ add_days('l.date_filed', 90)) }} as is_ended_within_90d,
    case when l.abated_date >= l.first_notice_date
         then {{ enforcement_days_between('l.first_notice_date', 'l.abated_date') }} end as days_notice_to_abatement,
    l.block_cnn as block_cnn,
    l.block_source as block_source,
    l.neighborhood_id as neighborhood_id,
    l.precinct_id as precinct_id,
    l.supervisor_district_num as supervisor_district_num,
    {{ enforcement_geo_id() }} as geo_id,
    l.tenant_id as tenant_id
from located l
cross join observed o
left join {{ ref('dim_weather_daily') }} w
    on l.date_filed = w.weather_date
