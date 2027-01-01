{{ config(materialized='view') }}

select
    {{ norm_str('id') }} as seismic_event_id,
    {{ utc_iso_to_ts('event_time') }} as event_ts,
    {{ sf_local_date(utc_iso_to_ts('event_time')) }} as event_date,
    {{ norm_str('type') }} as event_type,
    {{ to_dbl('mag') }} as magnitude,
    {{ norm_str('mag_type') }} as magnitude_type,
    {{ to_dbl('depth') }} as depth_km,
    {{ norm_str('status') }} as review_status,
    {{ norm_str('net') }} as source_network,
    {{ norm_str('place') }} as place_description,
    {{ to_dbl('latitude') }} as latitude,
    {{ to_dbl('longitude') }} as longitude
from {{ source('sf_civic_raw', 'raw_earthquakes') }}
where {{ norm_str('id') }} is not null
