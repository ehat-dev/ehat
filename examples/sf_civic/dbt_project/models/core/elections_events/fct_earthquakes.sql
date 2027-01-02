{{ config(materialized='incremental', unique_key='seismic_event_id') }}

select
    seismic_event_id,
    event_ts,
    {{ utc_hour('event_ts') }} as event_hour_utc,
    event_date,
    event_type,
    -- Nullable flags preserve the distinction between no events (NULL for a sparse sum)
    -- and events of other types (zero), including on ClickHouse.
    case when event_type is not null then {{ bool_flag("event_type = 'earthquake'") }} end as is_earthquake,
    case when event_type is not null then {{ bool_flag("event_type = 'quarry blast'") }} end as is_quarry_blast,
    case when event_type is not null then {{ bool_flag("event_type = 'explosion'") }} end as is_explosion,
    case when event_type is not null and magnitude is not null then {{ bool_flag("event_type = 'earthquake' and magnitude >= 3.0") }} end as is_significant_earthquake,
    magnitude,
    case when event_type = 'earthquake' then magnitude end as earthquake_magnitude,
    magnitude_type,
    depth_km,
    review_status,
    place_description,
    latitude,
    longitude
from {{ ref('stg_earthquakes') }}
where {{ sf_civic_as_of_cutoff() }} is null
   or event_date <= {{ sf_civic_as_of_cutoff() }}
