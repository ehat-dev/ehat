{{ config(materialized='incremental', unique_key='project_id') }}

-- Snapped to the nearest street block with the neighborhood-first hierarchy used by int_evictions.
with src as (
    select * from {{ ref('stg_affordable_housing_pipeline') }}
),
{{ nearest_block_by_geo('src', 'latitude', 'longitude', 'geo_nearest') }},
enriched as (
    select
        e.project_id as project_id,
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
        e.project_id as project_id,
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
pipeline_parcels as (
    select distinct parcel_number, tenant_id from {{ ref('int_development_pipeline') }} where parcel_number is not null
),
pipeline_cases as (
    select distinct case_no, tenant_id from {{ ref('int_development_pipeline') }} where case_no is not null
),
twins as (
    select total_units, affordable_units, neighborhood_name, supervisor_district_num
    from src
    where block is null
    group by total_units, affordable_units, neighborhood_name, supervisor_district_num
    having count(*) > 1
)

select
    s.project_id as project_id,
    s.project_status as project_status,
    s.construction_status as construction_status,
    {# Status values start with their stage number, e.g. "(3) Design with Entitlements Approved" #}
    {{ to_int('substr(s.construction_status, 2, 1)') }} as construction_stage,
    {{ parcel_normalize('s.block || s.lot') }} as parcel_number,
    s.planning_case_number as planning_case_number,
    s.lead_agency as lead_agency,
    s.housing_program as housing_program,
    s.project_type as project_type,
    s.housing_tenure as housing_tenure,
    {# Portal update date: the as-of date in the publisher's description (2023-09-30) is older than rows it contains #}
    s.snapshot_date as snapshot_date,
    s.building_permit_issued_date as building_permit_issued_date,
    s.estimated_completion_date as estimated_completion_date,
    s.total_units as total_units,
    s.affordable_units as affordable_units,
    s.family_units as family_units,
    s.senior_units as senior_units,
    s.homeless_units as homeless_units,
{%- for p in [20, 30, 40, 50, 55, 60, 80, 90, 100, 105, 110, 120, 130, 150, 'undeclared'] %}
    s.units_ami_{{ p }} as units_ami_{{ p }},
{%- endfor %}
    {{ bool_flag('pp.parcel_number is not null or pc.case_no is not null') }} as is_in_development_pipeline,
    {{ bool_flag('s.block is null and t.total_units is not null') }} as has_identical_unit_twin,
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
    on s.project_id = g.project_id
left join pipeline_parcels pp
    on {{ parcel_normalize('s.block || s.lot') }} = pp.parcel_number
   and g.tenant_id = pp.tenant_id
left join pipeline_cases pc
    on s.planning_case_number = pc.case_no
   and g.tenant_id = pc.tenant_id
left join twins t
    on s.total_units = t.total_units
   and s.affordable_units = t.affordable_units
   and s.neighborhood_name = t.neighborhood_name
   and s.supervisor_district_num = t.supervisor_district_num
