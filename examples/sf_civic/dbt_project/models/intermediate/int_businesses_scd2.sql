{{ config(materialized='incremental', unique_key='business_location_id') }}

-- Real SCD2 Registered Businesses spatial & validity enrichment (EAS address + 3x3 nearest-block fallback,
-- surrogate geo_id, district-consistent tenant_id, and non-null valid_from_date coalesced to 1900-01-01).
with biz_dedup as (
    select *
    from (
        select
            *,
            row_number() over (
                partition by business_location_id
                order by
                    coalesce(location_start_date, dba_start_date) desc nulls last,
                    coalesce(location_end_date, dba_end_date) desc nulls last,
                    certificate_number asc nulls last,
                    business_account_id asc nulls last,
                    business_location_id asc
            ) as rn
        from {{ ref('stg_businesses') }}
    ) t
    where rn = 1
),
addr_lookup as (
    select
        normalized_address,
        min(block_cnn) as mapped_block_cnn
    from {{ ref('dim_addresses') }}
    where normalized_address is not null
      and block_cnn is not null
    group by normalized_address
),
{{ nearest_block_by_geo('biz_dedup', 'latitude', 'longitude', 'geo_nearest') }},
enriched as (
    select
        z.business_location_id as business_location_id,
        z.certificate_number as certificate_number,
        z.business_account_id as business_account_id,
        z.normalized_address as normalized_address,
        z.zip_code as zip_code,
        z.latitude as latitude,
        z.longitude as longitude,
        coalesce(a.mapped_block_cnn, g.mapped_block_cnn) as block_cnn,
        coalesce(nh_own.neighborhood_id, b.neighborhood_id) as neighborhood_id,
        coalesce(nullif(z.supervisor_district_num, 0), b.supervisor_district_num) as supervisor_district_num,
        b.precinct_id as block_precinct_id,
        b.tenant_id as block_tenant_id,
        z.naics_code as naics_code,
        -- Later non-null start date between location start and DBA start (consistent with earliest non-null end date)
        case
            when z.location_start_date is not null and z.dba_start_date is not null
            then greatest(z.location_start_date, z.dba_start_date)
            else coalesce(z.location_start_date, z.dba_start_date)
        end as raw_valid_from_date,
        -- Earliest non-null end date between location closure and DBA closure
        case
            when z.location_end_date is not null and z.dba_end_date is not null
            then least(z.location_end_date, z.dba_end_date)
            else coalesce(z.location_end_date, z.dba_end_date)
        end as raw_valid_to_date,
        z.has_parking_tax as has_parking_tax,
        z.has_hotel_tax as has_hotel_tax,
        z.is_admin_closed as is_admin_closed
    from biz_dedup z
    left join addr_lookup a
        on z.normalized_address = a.normalized_address
    left join geo_nearest g
        on z.latitude = g.src_lat
       and z.longitude = g.src_lon
    left join {{ ref('dim_street_blocks') }} b
        on coalesce(a.mapped_block_cnn, g.mapped_block_cnn) = b.block_cnn
    left join {{ ref('dim_neighborhoods') }} nh_own
        on z.neighborhood_name = nh_own.neighborhood_name
),
resolved as (
    select
        e.business_location_id as business_location_id,
        e.certificate_number as certificate_number,
        e.business_account_id as business_account_id,
        e.normalized_address as normalized_address,
        e.zip_code as zip_code,
        e.latitude as latitude,
        e.longitude as longitude,
        e.block_cnn as block_cnn,
        e.neighborhood_id as neighborhood_id,
        coalesce(nh.primary_precinct_id, e.block_precinct_id) as precinct_id,
        e.supervisor_district_num as supervisor_district_num,
        coalesce(
            nullif(nullif(sd.tenant_id, ''), 'tenant_sf_citywide'),
            nullif(nullif(nh.primary_tenant_id, ''), 'tenant_sf_citywide'),
            nullif(nullif(e.block_tenant_id, ''), 'tenant_sf_citywide'),
            'tenant_sf_citywide'
        ) as tenant_id,
        e.naics_code as naics_code,
        -- Original nullable source start date BEFORE 1900-01-01 fallback or inverted-date clamping
        -- (used by businesses_catalog so missing dates stay NULL and inverted dates never shift cohorts).
        e.raw_valid_from_date as source_start_date,
        -- Coalesce missing source start dates to 1900-01-01 (flagged via has_missing_source_start_date)
        -- and clamp inverted SCD2 windows so valid_from_date <= valid_to_date always holds.
        case
            when e.raw_valid_from_date is null
            then {{ to_dt("'1900-01-01'") }}
            when e.raw_valid_to_date is not null and e.raw_valid_from_date > e.raw_valid_to_date
            then e.raw_valid_to_date
            else e.raw_valid_from_date
        end as valid_from_date,
        e.raw_valid_to_date as valid_to_date,
        {{ bool_flag('e.raw_valid_from_date is null') }} as has_missing_source_start_date,
        {{ bool_flag('e.raw_valid_from_date is not null and e.raw_valid_to_date is not null and e.raw_valid_from_date > e.raw_valid_to_date') }} as has_inverted_source_dates,
        {{ bool_flag('e.raw_valid_to_date is null and e.is_admin_closed = 0') }} as is_currently_active,
        e.has_parking_tax as has_parking_tax,
        e.has_hotel_tax as has_hotel_tax,
        e.is_admin_closed as is_admin_closed
    from enriched e
    left join {{ ref('dim_neighborhoods') }} nh
        on e.neighborhood_id = nh.neighborhood_id
    left join {{ ref('dim_supervisor_districts') }} sd
        on e.supervisor_district_num = sd.supervisor_district_num
)

select
    business_location_id,
    certificate_number,
    business_account_id,
    normalized_address,
    zip_code,
    latitude,
    longitude,
    block_cnn,
    neighborhood_id,
    precinct_id,
    supervisor_district_num,
    {{ geo_surrogate_id('block_cnn', 'neighborhood_id', 'precinct_id', 'supervisor_district_num') }} as geo_id,
    tenant_id,
    naics_code,
    source_start_date,
    valid_from_date,
    valid_to_date,
    has_missing_source_start_date,
    has_inverted_source_dates,
    is_currently_active,
    has_parking_tax,
    has_hotel_tax,
    is_admin_closed
from resolved
