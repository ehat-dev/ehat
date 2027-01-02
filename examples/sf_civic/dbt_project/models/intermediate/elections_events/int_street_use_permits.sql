{{ config(materialized='incremental', unique_key='permit_segment_id') }}

-- Geography: the permit's CNN is a street block or an intersection node. Intersection rows take the nearest
-- block by coordinates, then published neighborhood and district win over the block's.
with masked as (
    select
        permit_segment_id,
        permit_number,
        cnn,
        permit_type,
        permit_status,
        case when s.approved_date > {{ sf_civic_as_of_cutoff() }} then {{ null_dt() }} else s.approved_date end as approved_date,
        permit_start_date,
        case when s.permit_end_date > {{ sf_civic_as_of_cutoff() }} then {{ null_dt() }} else s.permit_end_date end as permit_end_date,
        -- Qualify the source so ClickHouse never resolves this to the masked alias above.
        {{ bool_flag("coalesce(s.permit_end_date > " ~ sf_civic_as_of_cutoff() ~ ", false)") }} as is_end_date_after_as_of,
        zip_code,
        neighborhood_name,
        supervisor_district_num,
        latitude,
        longitude
    from {{ ref('stg_street_use_permits') }} s
    where {{ sf_civic_as_of_cutoff() }} is null
       or permit_start_date <= {{ sf_civic_as_of_cutoff() }}
),
nodes as (
    select from_intersection_cnn as node_cnn from {{ ref('dim_street_blocks') }} where from_intersection_cnn is not null
    union distinct
    select to_intersection_cnn as node_cnn from {{ ref('dim_street_blocks') }} where to_intersection_cnn is not null
),
off_block as (
    select m.latitude as latitude, m.longitude as longitude
    from masked m
    left join {{ ref('dim_street_blocks') }} b
        on m.cnn = b.block_cnn
    where b.block_cnn is null
),
{{ nearest_block_by_geo('off_block', 'latitude', 'longitude', 'geo_nearest') }},
located as (
    select
        m.permit_segment_id as permit_segment_id,
        coalesce(d.block_cnn, g.mapped_block_cnn) as mapped_block_cnn,
        case
            when d.block_cnn is not null then 'street_block'
            when i.node_cnn is not null then 'intersection'
            else 'unmatched'
        end as location_type
    from masked m
    left join {{ ref('dim_street_blocks') }} d
        on m.cnn = d.block_cnn
    left join nodes i
        on m.cnn = i.node_cnn
    left join geo_nearest g
        on m.latitude = g.src_lat
       and m.longitude = g.src_lon
),
enriched as (
    select
        m.permit_segment_id as permit_segment_id,
        m.permit_number as permit_number,
        m.permit_type as permit_type,
        m.permit_status as permit_status,
        m.approved_date as approved_date,
        m.permit_start_date as permit_start_date,
        m.permit_end_date as permit_end_date,
        m.is_end_date_after_as_of as is_end_date_after_as_of,
        l.location_type as location_type,
        l.mapped_block_cnn as block_cnn,
        coalesce(nh_own.neighborhood_id, b.neighborhood_id) as neighborhood_id,
        b.precinct_id as block_precinct_id,
        coalesce(m.supervisor_district_num, b.supervisor_district_num) as supervisor_district_num,
        b.tenant_id as block_tenant_id,
        m.zip_code as zip_code,
        m.latitude as latitude,
        m.longitude as longitude
    from masked m
    inner join located l
        on m.permit_segment_id = l.permit_segment_id
    left join {{ ref('dim_street_blocks') }} b
        on l.mapped_block_cnn = b.block_cnn
    left join {{ ref('dim_neighborhoods') }} nh_own
        on m.neighborhood_name = nh_own.neighborhood_name
)

select
    e.permit_segment_id as permit_segment_id,
    e.permit_number as permit_number,
    e.permit_type as permit_type,
    case
        when e.permit_type in ('Excavation', 'ExcStreet') then 'excavation'
        when e.permit_type = 'TempOccup' then 'temporary_occupancy'
        else 'other'
    end as permit_category,
    e.permit_status as permit_status,
    {{ bool_flag("coalesce(e.permit_status in ('VOID', 'CANCELLED', 'WITHDRAW', 'DENIED'), false)") }} as is_dropped,
    {{ bool_flag("e.approved_date is not null and coalesce(e.permit_status not in ('VOID', 'CANCELLED', 'WITHDRAW', 'DENIED'), true)") }} as is_approved,
    e.approved_date as approved_date,
    e.permit_start_date as permit_start_date,
    e.permit_end_date as permit_end_date,
    e.is_end_date_after_as_of as is_end_date_after_as_of,
    e.location_type as location_type,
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
    e.zip_code as zip_code,
    e.latitude as latitude,
    e.longitude as longitude
from enriched e
left join {{ ref('dim_neighborhoods') }} nh
    on e.neighborhood_id = nh.neighborhood_id
left join {{ ref('dim_supervisor_districts') }} sd
    on e.supervisor_district_num = sd.supervisor_district_num
