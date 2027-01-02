{{ config(materialized='incremental', unique_key='incident_row_id') }}

-- SFPD incident reports with multi-date incident_date vs report_date (real late-filed reports),
-- bridged from CNN -> street block CNN + 3x3 nearest-block fallback, enriched with geo_id & tenant_id.
with dedup as (
    select *
    from (
        select
            *,
            row_number() over (
                partition by incident_row_id
                order by report_ts desc nulls last, incident_ts desc nulls last, incident_id asc nulls last, incident_row_id asc
            ) as rn
        from {{ ref('stg_sfpd_incidents') }}
    ) t
    where rn = 1
),
int_to_block as (
    select
        intersection_cnn,
        min(block_cnn) as mapped_block_cnn
    from (
        select from_intersection_cnn as intersection_cnn, block_cnn
        from {{ ref('dim_street_blocks') }}
        where from_intersection_cnn is not null
        union all
        select to_intersection_cnn as intersection_cnn, block_cnn
        from {{ ref('dim_street_blocks') }}
        where to_intersection_cnn is not null
    ) u
    group by intersection_cnn
),
{{ nearest_block_by_geo('dedup', 'latitude', 'longitude', 'geo_nearest') }},
enriched as (
    select
        s.incident_row_id as incident_row_id,
        s.incident_id as incident_id,
        s.incident_number as incident_number,
        s.incident_ts as incident_ts,
        s.incident_date as incident_date,
        s.report_ts as report_ts,
        coalesce(s.report_date, s.incident_date) as report_date,
        s.cnn as raw_cnn,
        coalesce(b_exact.block_cnn, ib.mapped_block_cnn, gb.mapped_block_cnn) as block_cnn,
        i_exact.intersection_cnn as intersection_cnn,
        coalesce(nh_own.neighborhood_id, i_exact.neighborhood_id, b_final.neighborhood_id) as neighborhood_id,
        p_own.precinct_id as own_precinct_id,
        i_exact.precinct_id as int_precinct_id,
        b_final.precinct_id as block_precinct_id,
        coalesce(s.supervisor_district_num, i_exact.supervisor_district_num, b_final.supervisor_district_num) as supervisor_district_num,
        i_exact.tenant_id as int_tenant_id,
        b_final.tenant_id as block_tenant_id,
        s.incident_category as incident_category,
        s.incident_subcategory as incident_subcategory,
        s.resolution as resolution,
        s.report_type_code as report_type_code,
        s.is_filed_online as is_filed_online,
        s.intersection_label as intersection_label,
        s.latitude as latitude,
        s.longitude as longitude
    from dedup s
    left join {{ ref('dim_street_blocks') }} b_exact
        on s.cnn = b_exact.block_cnn
    left join {{ ref('dim_intersections') }} i_exact
        on s.cnn = i_exact.intersection_cnn
    left join int_to_block ib
        on s.cnn = ib.intersection_cnn
    left join geo_nearest gb
        on s.latitude = gb.src_lat
       and s.longitude = gb.src_lon
    left join {{ ref('dim_street_blocks') }} b_final
        on coalesce(b_exact.block_cnn, ib.mapped_block_cnn, gb.mapped_block_cnn) = b_final.block_cnn
    left join {{ ref('dim_neighborhoods') }} nh_own
        on s.neighborhood_name = nh_own.neighborhood_name
    left join {{ ref('dim_police_precincts') }} p_own
        on s.precinct_name = p_own.precinct_name
),
resolved as (
    select
        e.incident_row_id as incident_row_id,
        e.incident_id as incident_id,
        e.incident_number as incident_number,
        e.incident_ts as incident_ts,
        e.incident_date as incident_date,
        w.weather_date as weather_date,
        e.report_ts as report_ts,
        e.report_date as report_date,
        case
            when e.report_ts is not null and e.incident_ts is not null and e.report_ts >= e.incident_ts
            then {{ diff_seconds('e.incident_ts', 'e.report_ts') }} / 3600.0
            else null
        end as report_delay_hours,
        e.raw_cnn as raw_cnn,
        e.block_cnn as block_cnn,
        e.intersection_cnn as intersection_cnn,
        e.neighborhood_id as neighborhood_id,
        coalesce(e.own_precinct_id, nh.primary_precinct_id, e.int_precinct_id, e.block_precinct_id) as precinct_id,
        e.supervisor_district_num as supervisor_district_num,
        coalesce(
            nullif(nullif(sd.tenant_id, ''), 'tenant_sf_citywide'),
            nullif(nullif(nh.primary_tenant_id, ''), 'tenant_sf_citywide'),
            nullif(nullif(e.int_tenant_id, ''), 'tenant_sf_citywide'),
            nullif(nullif(e.block_tenant_id, ''), 'tenant_sf_citywide'),
            'tenant_sf_citywide'
        ) as tenant_id,
        e.incident_category as incident_category,
        e.incident_subcategory as incident_subcategory,
        e.resolution as resolution,
        e.report_type_code as report_type_code,
        e.is_filed_online as is_filed_online,
        e.intersection_label as intersection_label,
        e.latitude as latitude,
        e.longitude as longitude
    from enriched e
    left join {{ ref('dim_neighborhoods') }} nh
        on e.neighborhood_id = nh.neighborhood_id
    left join {{ ref('dim_supervisor_districts') }} sd
        on e.supervisor_district_num = sd.supervisor_district_num
    left join {{ ref('dim_weather_daily') }} w
        on e.incident_date = w.weather_date
)

select
    incident_row_id,
    incident_id,
    incident_number,
    incident_ts,
    incident_date,
    weather_date,
    report_ts,
    report_date,
    report_delay_hours,
    raw_cnn,
    block_cnn,
    intersection_cnn,
    neighborhood_id,
    precinct_id,
    supervisor_district_num,
    {{ geo_surrogate_id('block_cnn', 'neighborhood_id', 'precinct_id', 'supervisor_district_num') }} as geo_id,
    tenant_id,
    incident_category,
    incident_subcategory,
    resolution,
    report_type_code,
    is_filed_online,
    intersection_label,
    latitude,
    longitude
from resolved
