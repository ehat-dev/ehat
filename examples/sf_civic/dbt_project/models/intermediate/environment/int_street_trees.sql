{{ config(materialized='incremental', unique_key='tree_id') }}

-- Geography comes from the tree's own CNN and neighborhood, with its street block as the fallback.
with enriched as (
    select
        t.tree_id as tree_id,
        b.block_cnn as block_cnn,
        coalesce(nh_own.neighborhood_id, b.neighborhood_id) as neighborhood_id,
        b.precinct_id as block_precinct_id,
        coalesce(t.supervisor_district_num, b.supervisor_district_num) as supervisor_district_num,
        b.tenant_id as block_tenant_id,
        t.legal_status as legal_status,
        t.species as species,
        t.species_latin_name as species_latin_name,
        t.species_common_name as species_common_name,
        -- The publisher calls every record a tree, but some species texts still name a stump, an empty site, paving or a shrub
        case
            when lower(coalesce(t.species_latin_name, '')) like 'stump%'
              or lower(coalesce(t.species_latin_name, '')) like 'planting site%'
              or lower(coalesce(t.species_latin_name, '')) like 'potential site%'
              or lower(coalesce(t.species_latin_name, '')) like 'basin(s)%'
              or lower(coalesce(t.species_latin_name, '')) like 'paved%'
              or lower(coalesce(t.species_latin_name, '')) in ('pave', 'shrub', 'private shrub', 'landscape plants', 'ornamental not tree')
              or lower(coalesce(t.species_common_name, '')) like 'planting site%'
              or lower(coalesce(t.species_common_name, '')) like 'potential site%'
                then 'not_a_tree'
            when lower(coalesce(t.species_latin_name, '')) in ('', 'other', 'tree', 'tree(s)', 'palm (unknown genus)') then 'unidentified'
            else 'identified'
        end as species_status,
        t.site_info as site_info,
        t.planter as planter,
        t.planted_date as planted_date,
        t.diameter_in as diameter_in,
        t.diameter_range_code as diameter_range_code,
        t.plot_size as plot_size,
        t.zip_code as zip_code,
        t.latitude as latitude,
        t.longitude as longitude
    from {{ ref('stg_street_trees') }} t
    left join {{ ref('dim_street_blocks') }} b
        on t.block_cnn = b.block_cnn
    left join {{ ref('dim_neighborhoods') }} nh_own
        on t.neighborhood_name = nh_own.neighborhood_name
)

select
    e.tree_id as tree_id,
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
    e.legal_status as legal_status,
    e.species as species,
    e.species_latin_name as species_latin_name,
    e.species_common_name as species_common_name,
    e.species_status as species_status,
    e.site_info as site_info,
    e.planter as planter,
    e.planted_date as planted_date,
    e.diameter_in as diameter_in,
    e.diameter_range_code as diameter_range_code,
    e.plot_size as plot_size,
    e.zip_code as zip_code,
    e.latitude as latitude,
    e.longitude as longitude
from enriched e
left join {{ ref('dim_neighborhoods') }} nh
    on e.neighborhood_id = nh.neighborhood_id
left join {{ ref('dim_supervisor_districts') }} sd
    on e.supervisor_district_num = sd.supervisor_district_num
