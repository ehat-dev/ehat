{{ config(materialized='incremental', unique_key='tree_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

select
    tree_id,
    -- Only this inventory snapshot needs a shared date. A new latest planting
    -- must not also rewrite unchanged trees in the intermediate relation.
    (select max(planted_date) from {{ ref('int_street_trees') }}) as inventory_date,
    planted_date,
    block_cnn,
    {{ geo_surrogate_id('block_cnn', 'neighborhood_id', 'precinct_id', 'supervisor_district_num') }} as geo_id,
    tenant_id,
    zip_code,
    legal_status,
    species,
    species_latin_name,
    species_common_name,
    species_status,
    case
        when species_status = 'identified' then lower(species_latin_name)
        else {{ null_str() }}
    end as identified_species,
    site_info,
    planter,
    diameter_in,
    diameter_range_code,
    plot_size,
    latitude,
    longitude,
    'DPW' as department_code
from {{ ref('int_street_trees') }}
