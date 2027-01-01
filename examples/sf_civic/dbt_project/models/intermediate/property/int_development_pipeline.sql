{{ config(materialized='incremental', unique_key='project_key') }}

-- Snapped to the nearest street block with the neighborhood-first hierarchy used by int_evictions.
with src as (
    select * from {{ ref('stg_development_pipeline') }}
),
{{ nearest_block_by_geo('src', 'latitude', 'longitude', 'geo_nearest') }},
enriched as (
    select
        e.project_key as project_key,
        gb.mapped_block_cnn as block_cnn,
        coalesce(nh_own.neighborhood_id, b.neighborhood_id) as neighborhood_id,
        b.precinct_id as block_precinct_id,
        coalesce(e.supervisor_district_num, b.supervisor_district_num) as supervisor_district_num,
        b.tenant_id as block_tenant_id
    from src e
    left join geo_nearest gb
        on e.latitude = gb.src_lat
       and e.longitude = gb.src_lon
    left join {{ ref('dim_street_blocks') }} b
        on gb.mapped_block_cnn = b.block_cnn
    left join {{ ref('dim_neighborhoods') }} nh_own
        on e.neighborhood_name = nh_own.neighborhood_name
),
geo as (
    select
        e.project_key as project_key,
        e.block_cnn as block_cnn,
        e.neighborhood_id as neighborhood_id,
        coalesce(nh.primary_precinct_id, e.block_precinct_id) as precinct_id,
        e.supervisor_district_num as supervisor_district_num,
        {{ property_tenant_id('sd.tenant_id', 'nh.primary_tenant_id', 'e.block_tenant_id') }} as tenant_id
    from enriched e
    left join {{ ref('dim_neighborhoods') }} nh
        on e.neighborhood_id = nh.neighborhood_id
    left join {{ ref('dim_supervisor_districts') }} sd
        on e.supervisor_district_num = sd.supervisor_district_num
),
permit_keys as (
    select
        s.permit_number as permit_number,
        s.parcel_number as parcel_number,
        g.tenant_id as tenant_id
    from src s
    inner join geo g
        on s.project_key = g.project_key
),
{{ permit_links('permit_keys', 'permit_number', 'parcel_number') }}

select
    s.project_key as project_key,
    s.case_no as case_no,
    s.permit_number as permit_number,
    pl.permit_record_id as permit_record_id,
    s.parcel_number as parcel_number,
    s.pipeline_status as pipeline_status,
    case s.pipeline_status
        when 'PL Filed' then 1
        when 'PL Approved' then 2
        when 'BP Filed' then 3
        when 'BP Approved' then 4
        when 'BP Issued' then 5
        when 'Construction' then 6
    end as status_order,
    s.snapshot_date as snapshot_date,
    s.status_date as status_date,
    s.planning_approved_date as planning_approved_date,
    s.has_approved_entitlement as has_approved_entitlement,
    s.net_pipeline_units as net_pipeline_units,
    s.new_pipeline_units as new_pipeline_units,
    s.proposed_units as proposed_units,
    s.completed_new_units as completed_new_units,
    s.affordable_units as affordable_units,
    s.is_adu as is_adu,
    s.is_state_density_bonus as is_state_density_bonus,
    s.has_development_agreement as has_development_agreement,
    {# PRX cases are development-agreement parents holding the units not yet split into permits #}
    {{ bool_flag("coalesce(s.case_no, '') like '%PRX'") }} as is_master_project,
    s.non_residential_net_sqft as non_residential_net_sqft,
    s.zoning_district as zoning_district,
    g.block_cnn as block_cnn,
    g.neighborhood_id as neighborhood_id,
    g.precinct_id as precinct_id,
    g.supervisor_district_num as supervisor_district_num,
    {{ geo_surrogate_id('g.block_cnn', 'g.neighborhood_id', 'g.precinct_id', 'g.supervisor_district_num') }} as geo_id,
    g.tenant_id as tenant_id,
    s.latitude as latitude,
    s.longitude as longitude
from src s
inner join geo g
    on s.project_key = g.project_key
left join permit_links pl
    on s.permit_number = pl.permit_number
   and g.tenant_id = pl.tenant_id
   and coalesce(s.parcel_number, '') = pl.parcel_key
