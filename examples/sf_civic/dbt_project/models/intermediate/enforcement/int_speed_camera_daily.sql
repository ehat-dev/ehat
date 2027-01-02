{{ config(materialized='incremental', unique_key='camera_day_id') }}

-- One row per camera direction per day. Only warnings were issued before the first citations on 2025-08-05.
with src as (
    select
        enforcement_date,
        site_id,
        camera_location,
        block_start as number_low,
        block_start + 99 as number_high,
        case when street_side = 'odd' then 1 when street_side = 'even' then 0 end as number_parity,
        street_name,
        enforcement_type,
        warnings_issued,
        citations_issued,
        posted_speed_mph,
        avg_issued_speed_mph,
        over_11_15_mph,
        over_16_20_mph,
        over_21_plus_mph,
        neighborhood_name,
        district_num,
        latitude,
        longitude
    from {{ ref('stg_speed_camera_citations') }}
),
{{ enforcement_locate('src', ['enforcement_date', 'site_id', 'camera_location', 'enforcement_type', 'warnings_issued', 'citations_issued', 'posted_speed_mph', 'avg_issued_speed_mph', 'over_11_15_mph', 'over_16_20_mph', 'over_21_plus_mph', 'neighborhood_name', 'district_num', 'latitude', 'longitude'], block_from='street_range') }}

select
    l.enforcement_date as enforcement_date,
    l.site_id as site_id,
    l.camera_location as camera_location,
    l.enforcement_type as enforcement_type,
    l.warnings_issued as warnings_issued,
    l.citations_issued as citations_issued,
    l.posted_speed_mph as posted_speed_mph,
    l.avg_issued_speed_mph as avg_issued_speed_mph,
    l.over_11_15_mph as over_11_15_mph,
    l.over_16_20_mph as over_16_20_mph,
    l.over_21_plus_mph as over_21_plus_mph,
    l.latitude as latitude,
    l.longitude as longitude,
    concat({{ to_str('l.enforcement_date') }}, '|', l.site_id) as camera_day_id,
    l.warnings_issued + l.citations_issued as total_issued,
    -- No else branch: ClickHouse then sums an empty table to null, like the other engines, not to 0.
    case when l.warnings_issued + l.citations_issued > 0 then 1 when l.warnings_issued + l.citations_issued <= 0 then 0 end as is_active_day,
    {{ bool_flag("l.enforcement_date >= " ~ to_dt("'2025-08-05'")) }} as is_citation_period,
    case when l.enforcement_date >= {{ to_dt("'2025-08-05'") }} then l.citations_issued end as citation_period_citations,
    case when l.enforcement_date >= {{ to_dt("'2025-08-05'") }} then l.warnings_issued + l.citations_issued end as citation_period_issued,
    l.over_11_15_mph + l.over_16_20_mph + l.over_21_plus_mph as bucketed_count,
    case when l.over_11_15_mph is not null and l.over_16_20_mph is not null then l.over_21_plus_mph end as bucketed_over_21_count,
    case when l.avg_issued_speed_mph is not null then l.warnings_issued + l.citations_issued end as speed_weight,
    l.avg_issued_speed_mph * (l.warnings_issued + l.citations_issued) as speed_weighted_sum,
    l.block_cnn as block_cnn,
    l.block_source as block_source,
    l.neighborhood_id as neighborhood_id,
    l.precinct_id as precinct_id,
    l.supervisor_district_num as supervisor_district_num,
    {{ enforcement_geo_id() }} as geo_id,
    l.tenant_id as tenant_id
from located l
