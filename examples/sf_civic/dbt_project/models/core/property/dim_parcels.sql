{{ config(materialized='incremental', unique_key='parcel_join_key') }}

-- One row per tenant and assessor parcel seen in the city address list or in a parcel-level source. About three parcels in
-- ten on the tax roll have no city address, so addresses alone would leave their facts without a parcel.
-- Each row is built from its own tenant's records only: a parcel recorded under two tenants gets one row in each, and
-- neither row shows what the other tenant holds.
-- The int_ models are read instead of their fct_ copies because dim_geo_hierarchy already builds them in every suite.
{%- set record_models = [
    'int_property_tax_rolls', 'int_development_pipeline', 'int_affordable_housing_pipeline', 'int_housing_production',
    'int_building_inspections', 'int_dbi_complaints', 'int_dbi_violations', 'int_permit_inspection_funnel'
] %}
with observed as (
    select
        tenant_id,
        {{ parcel_normalize('parcel_number') }} as parcel_number,
        block_cnn,
        neighborhood_id,
        supervisor_district_num,
        1 as is_address
    from {{ ref('dim_addresses') }}
{%- for m in record_models %}

    union all

    select
        tenant_id,
        {{ parcel_normalize('parcel_number') }} as parcel_number,
        block_cnn,
        neighborhood_id,
        supervisor_district_num,
        0 as is_address
    from {{ ref(m) }}
{%- endfor %}

    union all

    select
        p.tenant_id as tenant_id,
        {{ parcel_normalize('p.parcel_number') }} as parcel_number,
        g.block_cnn as block_cnn,
        g.neighborhood_id as neighborhood_id,
        g.supervisor_district_num as supervisor_district_num,
        0 as is_address
    from {{ ref('fct_building_permits') }} p
    left join {{ ref('dim_geo_hierarchy') }} g
        on p.geo_id = g.geo_id
),
observed_parcels as (
    select
        o.tenant_id as tenant_id,
        o.parcel_number as parcel_number,
        max(o.is_address) as has_city_address,
        {{ parcel_only_value('o.block_cnn', 'o.is_address') }} as only_block_cnn,
        {{ parcel_only_value('o.neighborhood_id', 'o.is_address') }} as only_neighborhood_id,
        {{ parcel_only_value('o.supervisor_district_num', 'o.is_address') }} as only_district_num
    from observed o
    where o.parcel_number is not null
    group by o.tenant_id, o.parcel_number
),
-- A map lot can stand for many condominium parcels. Only borrow a block when all its addresses
-- in this tenant identify one block and the parcel has no address or direct block of its own.
map_blocks as (
    select
        d.tenant_id as tenant_id,
        p.map_parcel_number as map_parcel_number,
        min(d.block_cnn) as shared_block
    from {{ ref('dim_addresses') }} d
    inner join {{ ref('stg_parcel_locations') }} p
        on {{ parcel_normalize('d.parcel_number') }} = p.parcel_number
    where p.map_parcel_number is not null
    group by d.tenant_id, p.map_parcel_number
    having count(distinct d.block_cnn) = 1
),
parcels as (
    select
        o.tenant_id as tenant_id,
        o.parcel_number as parcel_number,
        o.has_city_address as has_city_address,
        coalesce(o.only_block_cnn, case when o.has_city_address = 0 then m.shared_block end) as only_block_cnn,
        coalesce(o.only_neighborhood_id, nh.neighborhood_id) as only_neighborhood_id,
        coalesce(o.only_district_num, p.supervisor_district_num) as only_district_num
    from observed_parcels o
    left join {{ ref('stg_parcel_locations') }} p
        on o.parcel_number = p.parcel_number
    left join map_blocks m
        on o.tenant_id = m.tenant_id and p.map_parcel_number = m.map_parcel_number
    left join {{ ref('dim_neighborhoods') }} nh
        on p.neighborhood_name = nh.neighborhood_name
),
-- Centroids are public geography. A fallback address belongs only to its tenant.
-- Multiple, ambiguous or out-of-map address points must not fall back to the street.
address_precincts as (
    select
        d.tenant_id as tenant_id,
        {{ parcel_normalize('d.parcel_number') }} as parcel_number,
        case when count(a.election_precinct_id) = count(*) and count(distinct a.election_precinct_id) = 1
             then min(a.election_precinct_id) end as only_election_precinct_id
    from {{ ref('dim_addresses') }} d
    inner join {{ source('sf_civic_raw', '_sf_civic_precinct_assignments') }} a
        on a.point_kind = 'address' and a.point_key = {{ to_str('d.eas_address_id') }}
    group by d.tenant_id, {{ parcel_normalize('d.parcel_number') }}
),
located as (
    select
        p.tenant_id as tenant_id,
        p.parcel_number as parcel_number,
        p.has_city_address as has_city_address,
        p.only_block_cnn as block_cnn,
        p.only_neighborhood_id as neighborhood_id,
        coalesce(nh.primary_precinct_id, b.precinct_id) as precinct_id,
        p.only_district_num as supervisor_district_num,
        nh.neighborhood_geo_id as neighborhood_geo_id,
        case when c.point_key is not null or a.parcel_number is not null then 1 else 0 end as has_parcel_point,
        coalesce(c.election_precinct_id, a.only_election_precinct_id) as assigned_election_precinct_id,
        b.election_precinct_id as block_election_precinct_id
    from parcels p
    left join {{ ref('dim_street_blocks') }} b
        on p.only_block_cnn = b.block_cnn
    left join {{ ref('dim_neighborhoods') }} nh
        on p.only_neighborhood_id = nh.neighborhood_id
    left join {{ source('sf_civic_raw', '_sf_civic_precinct_assignments') }} c
        on c.point_kind = 'parcel' and p.parcel_number = c.point_key
    left join address_precincts a
        on p.tenant_id = a.tenant_id and p.parcel_number = a.parcel_number
)

select
    concat(l.tenant_id, '|', l.parcel_number) as parcel_join_key,
    l.parcel_number as parcel_number,
    l.has_city_address as has_city_address,
    -- dim_geo_hierarchy holds only combinations it has seen and cannot read this model without a cycle, so a combination
    -- it lacks takes the finest coarser row that exists.
    coalesce(
        g_full.geo_id,
        g_area.geo_id,
        l.neighborhood_geo_id,
        g_district.geo_id,
        {{ geo_surrogate_id(null_int(), null_str(), null_str(), null_int()) }}
    ) as geo_id,
    l.block_cnn as block_cnn,
    l.neighborhood_id as neighborhood_id,
    l.supervisor_district_num as supervisor_district_num,
    case
        when l.has_parcel_point = 1 then l.assigned_election_precinct_id
        else l.block_election_precinct_id
    end as election_precinct_id,
    case
        when l.assigned_election_precinct_id is not null then 'parcel'
        when l.has_parcel_point = 1 then null
        when l.block_election_precinct_id is not null then 'street_block'
    end as election_precinct_source,
    l.tenant_id as tenant_id
from located l
left join {{ ref('dim_geo_hierarchy') }} g_full
    on {{ geo_surrogate_id('l.block_cnn', 'l.neighborhood_id', 'l.precinct_id', 'l.supervisor_district_num') }} = g_full.geo_id
left join {{ ref('dim_geo_hierarchy') }} g_area
    on {{ geo_surrogate_id(null_int(), 'l.neighborhood_id', 'l.precinct_id', 'l.supervisor_district_num') }} = g_area.geo_id
left join {{ ref('dim_geo_hierarchy') }} g_district
    on {{ geo_surrogate_id(null_int(), null_str(), null_str(), 'l.supervisor_district_num') }} = g_district.geo_id
