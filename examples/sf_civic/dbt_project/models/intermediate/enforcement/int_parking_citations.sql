{{ config(materialized='incremental', unique_key='citation_id') }}

-- A digit sample of parking citations (see the source description); Muni fare citations are excluded.
with src as (
    select
        citation_id,
        issued_ts,
        issued_date,
        issued_local_hour,
        violation_code,
        violation_desc,
        block_start as number_low,
        block_start + 99 as number_high,
        case when street_side = 'odd' then 1 when street_side = 'even' then 0 end as number_parity,
        street_name,
        case when block_start is not null and street_name is not null
             then concat({{ to_str('block_start') }}, ' block of ', street_name, ', ', street_side, ' side') end as cited_block_side,
        plate_state,
        fine_amount_usd,
        neighborhood_name,
        district_num,
        latitude,
        longitude
    from {{ ref('stg_parking_citations') }}
),
{{ enforcement_locate('src', ['citation_id', 'issued_ts', 'issued_date', 'issued_local_hour', 'violation_code', 'violation_desc', 'cited_block_side', 'plate_state', 'fine_amount_usd', 'neighborhood_name', 'district_num', 'latitude', 'longitude'], block_from='street_range') }}

select
    l.citation_id as citation_id,
    l.issued_ts as issued_ts,
    l.issued_date as issued_date,
    l.issued_local_hour as issued_local_hour,
    l.violation_code as violation_code,
    l.violation_desc as violation_desc,
    l.cited_block_side as cited_block_side,
    l.plate_state as plate_state,
    l.fine_amount_usd as fine_amount_usd,
    l.latitude as latitude,
    l.longitude as longitude,
    w.weather_date as weather_date,
    {{ bool_flag("coalesce(l.plate_state, 'CA') <> 'CA'") }} as is_out_of_state,
    {{ bool_flag("l.plate_state is not null") }} as has_plate_state,
    {{ bool_flag("coalesce(l.violation_desc, '') = 'STR CLEAN'") }} as is_street_cleaning,
    {{ bool_flag("coalesce(l.fine_amount_usd, 0) > 0") }} as is_fined,
    l.block_cnn as block_cnn,
    l.block_source as block_source,
    l.neighborhood_id as neighborhood_id,
    l.precinct_id as precinct_id,
    l.supervisor_district_num as supervisor_district_num,
    {{ enforcement_geo_id() }} as geo_id,
    l.tenant_id as tenant_id
from located l
left join {{ ref('dim_weather_daily') }} w
    on l.issued_date = w.weather_date
