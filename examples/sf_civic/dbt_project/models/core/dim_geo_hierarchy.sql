{{ config(materialized='incremental', unique_key='geo_id') }}

-- Conformed Geographic Hierarchy Bridge (13th public dimension):
-- Unifies every canonical block, neighborhood, precinct, supervisor district, and citywide_unknown
-- fallback plus every observed geographic combination across all 11 intermediate enrichment tables
-- into a single deterministic surrogate key (`geo_id`) pointing to normalized base dimensions.
with all_tuples as (
    -- Canonical base dimensions
    select distinct
        block_cnn,
        neighborhood_id,
        precinct_id,
        supervisor_district_num
    from {{ ref('dim_street_blocks') }}

    union all

    select distinct
        {{ null_int() }} as block_cnn,
        neighborhood_id,
        {{ null_str() }} as precinct_id,
        {{ null_int() }} as supervisor_district_num
    from {{ ref('dim_neighborhoods') }}

    union all

    select distinct
        {{ null_int() }} as block_cnn,
        neighborhood_id,
        primary_precinct_id as precinct_id,
        primary_supervisor_district_num as supervisor_district_num
    from {{ ref('dim_neighborhoods') }}

    union all

    select distinct
        {{ null_int() }} as block_cnn,
        {{ null_str() }} as neighborhood_id,
        precinct_id,
        {{ null_int() }} as supervisor_district_num
    from {{ ref('dim_police_precincts') }}

    union all

    select distinct
        {{ null_int() }} as block_cnn,
        {{ null_str() }} as neighborhood_id,
        {{ null_str() }} as precinct_id,
        supervisor_district_num
    from {{ ref('dim_supervisor_districts') }}

    union all

    -- Citywide unknown fallback row
    select
        {{ null_int() }} as block_cnn,
        {{ null_str() }} as neighborhood_id,
        {{ null_str() }} as precinct_id,
        {{ null_int() }} as supervisor_district_num

    union all

    -- All 11 intermediate spatial-enrichment tables (including both origin & destination for bike trips)
    select distinct
        block_cnn,
        neighborhood_id,
        precinct_id,
        supervisor_district_num
    from {{ ref('int_311_cases') }}

    union all

    select distinct
        block_cnn,
        neighborhood_id,
        precinct_id,
        supervisor_district_num
    from {{ ref('int_311_open_backlog') }}

    union all

    select distinct
        block_cnn,
        neighborhood_id,
        precinct_id,
        supervisor_district_num
    from {{ ref('int_traffic_crashes') }}

    union all

    select distinct
        block_cnn,
        neighborhood_id,
        precinct_id,
        supervisor_district_num
    from {{ ref('int_sfpd_incidents') }}

    union all

    select distinct
        block_cnn,
        neighborhood_id,
        precinct_id,
        supervisor_district_num
    from {{ ref('int_fire_ems_calls') }}

    union all

    select distinct
        block_cnn,
        neighborhood_id,
        precinct_id,
        supervisor_district_num
    from {{ ref('int_parking_transactions') }}

    union all

    select distinct
        block_cnn,
        neighborhood_id,
        precinct_id,
        supervisor_district_num
    from {{ ref('int_building_permits') }}

    union all

    select distinct
        block_cnn,
        neighborhood_id,
        precinct_id,
        supervisor_district_num
    from {{ ref('int_evictions') }}

    union all

    select distinct
        start_block_cnn as block_cnn,
        start_neighborhood_id as neighborhood_id,
        start_precinct_id as precinct_id,
        start_supervisor_district_num as supervisor_district_num
    from {{ ref('int_bike_trips') }}

    union all

    select distinct
        end_block_cnn as block_cnn,
        end_neighborhood_id as neighborhood_id,
        end_precinct_id as precinct_id,
        end_supervisor_district_num as supervisor_district_num
    from {{ ref('int_bike_trips') }}

    union all

    select distinct
        block_cnn,
        neighborhood_id,
        precinct_id,
        supervisor_district_num
    from {{ ref('int_businesses_scd2') }}

    union all

    select distinct
        block_cnn,
        neighborhood_id,
        precinct_id,
        supervisor_district_num
    from {{ ref('int_muni_stops') }}
{%- for pack_geo_model in var('sf_civic_pack_geo_models', []) %}

    union all

    select distinct
        block_cnn,
        neighborhood_id,
        precinct_id,
        supervisor_district_num
    from {{ ref(pack_geo_model) }}
{%- endfor %}
),
dedup_tuples as (
    select distinct
        block_cnn,
        neighborhood_id,
        precinct_id,
        supervisor_district_num
    from all_tuples
)

select
    {{ geo_surrogate_id('t.block_cnn', 't.neighborhood_id', 't.precinct_id', 't.supervisor_district_num') }} as geo_id,
    {{ geo_grain_label('t.block_cnn', 't.neighborhood_id', 't.precinct_id', 't.supervisor_district_num') }} as geo_grain,
    t.block_cnn as block_cnn,
    t.neighborhood_id as neighborhood_id,
    t.precinct_id as precinct_id,
    t.supervisor_district_num as supervisor_district_num,
    -- Follows from the block, so it is not part of geo_id. Coarser rows span many election precincts and stay null.
    b.election_precinct_id as election_precinct_id
from dedup_tuples t
left join {{ ref('dim_street_blocks') }} b
    on t.block_cnn = b.block_cnn
