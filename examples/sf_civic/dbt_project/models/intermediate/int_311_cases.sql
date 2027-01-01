{{ config(materialized='incremental', unique_key='case_id') }}

-- Shared deduplicated & block/neighborhood/precinct/district/geo_id-enriched 311 cases
-- (both pre-window carry-in and in-window rows) so fct_311_cases and fct_311_open_backlog
-- share 100% identical geographic and tenant attribution.
with dedup as (
    select *
    from (
        select
            *,
            row_number() over (
                partition by case_id
                order by updated_ts desc nulls last, closed_ts desc nulls last, opened_ts desc nulls last, case_id asc
            ) as rn
        from {{ ref('stg_311_cases') }}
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
-- Some 311 exports use (0,0) for a named crossing. Resolve the street pair
-- only if it names one intersection and all incident blocks agree on the
-- surrounding geography. Use the same representative block as traffic crashes.
{{ street_crossing_ctes() }},
agreed as (
    select
        node_id,
        min(block_cnn) as mapped_block_cnn,
        min(supervisor_district_num) as district,
        min(precinct_id) as police_precinct_id,
        min(neighborhood_id) as neighborhood
    from legs
    group by node_id
    having count(*) > 1
    {% for key in ['neighborhood_id', 'precinct_id', 'supervisor_district_num', 'tenant_id', 'election_precinct_id'] %}
       and count({{ key }}) = count(*) and min({{ key }}) = max({{ key }})
    {% endfor %}
),
crossing_lookup as (
    select
        concat('INTERSECTION OF ', c.road_a, ' AND ', c.road_b) as crossing,
        a.mapped_block_cnn as mapped_block_cnn,
        a.district as district, a.police_precinct_id as police_precinct_id, a.neighborhood as neighborhood
    from crossings c
    inner join agreed a on c.crossing_id = a.node_id
),
{{ nearest_block_by_geo('dedup', 'latitude', 'longitude', 'geo_nearest') }},
enriched as (
    select
        c.case_id as case_id,
        c.opened_ts as opened_ts,
        c.opened_date as opened_date,
        c.closed_ts as closed_ts,
        c.closed_date as closed_date,
        c.updated_ts as updated_ts,
        coalesce(c.updated_date, c.opened_date) as updated_date,
        -- A named intersection is a block reference, not a geocoded point.
        -- It must match the reported districts and cannot impute a neighborhood
        -- or change the tenant used for the open-case history.
        coalesce(a.mapped_block_cnn, gb.mapped_block_cnn,
            case when c.neighborhood_name is null or nh_own.neighborhood_id = x.neighborhood
                 then x.mapped_block_cnn end) as block_cnn,
        coalesce(nh_own.neighborhood_id, b.neighborhood_id) as neighborhood_id,
        p_own.precinct_id as own_precinct_id,
        b.precinct_id as block_precinct_id,
        coalesce(c.supervisor_district_num, b.supervisor_district_num) as supervisor_district_num,
        b.tenant_id as block_tenant_id,
        c.status_description as status_description,
        c.agency_responsible as agency_responsible,
        c.service_name as service_name,
        c.service_subtype as service_subtype,
        c.intake_source as intake_source,
        c.normalized_address as normalized_address,
        c.latitude as latitude,
        c.longitude as longitude
    from dedup c
    left join addr_lookup a
        on c.street_address = a.normalized_address
    left join geo_nearest gb
        on c.latitude = gb.src_lat
       and c.longitude = gb.src_lon
    left join {{ ref('dim_street_blocks') }} b
        on coalesce(a.mapped_block_cnn, gb.mapped_block_cnn) = b.block_cnn
    left join {{ ref('dim_neighborhoods') }} nh_own
        on c.neighborhood_name = nh_own.neighborhood_name
    left join {{ ref('dim_police_precincts') }} p_own
        on c.precinct_name = p_own.precinct_name
    left join crossing_lookup x
        on c.street_address = x.crossing
       and c.supervisor_district_num = x.district
       and p_own.precinct_id = x.police_precinct_id
       and (c.latitude is null or c.longitude is null or (c.latitude = 0 and c.longitude = 0))
),
resolved as (
    select
        e.case_id as case_id,
        e.opened_ts as opened_ts,
        e.opened_date as opened_date,
        w.weather_date as weather_date,
        e.closed_ts as closed_ts,
        e.closed_date as closed_date,
        e.updated_ts as updated_ts,
        e.updated_date as updated_date,
        {{ bool_flag('e.closed_ts is not null') }} as is_closed,
        case
            when e.closed_ts is not null and e.opened_ts is not null and e.closed_ts >= e.opened_ts
            then {{ diff_seconds('e.opened_ts', 'e.closed_ts') }}
            else null
        end as resolution_seconds,
        e.block_cnn as block_cnn,
        e.neighborhood_id as neighborhood_id,
        coalesce(e.own_precinct_id, nh.primary_precinct_id, e.block_precinct_id) as precinct_id,
        e.supervisor_district_num as supervisor_district_num,
        coalesce(
            nullif(nullif(sd.tenant_id, ''), 'tenant_sf_citywide'),
            nullif(nullif(nh.primary_tenant_id, ''), 'tenant_sf_citywide'),
            nullif(nullif(e.block_tenant_id, ''), 'tenant_sf_citywide'),
            'tenant_sf_citywide'
        ) as tenant_id,
        e.status_description as status_description,
        e.agency_responsible as agency_responsible,
        e.service_name as service_name,
        e.service_subtype as service_subtype,
        e.intake_source as intake_source,
        e.normalized_address as normalized_address,
        e.latitude as latitude,
        e.longitude as longitude
    from enriched e
    left join {{ ref('dim_neighborhoods') }} nh
        on e.neighborhood_id = nh.neighborhood_id
    left join {{ ref('dim_supervisor_districts') }} sd
        on e.supervisor_district_num = sd.supervisor_district_num
    left join {{ ref('dim_weather_daily') }} w
        on e.opened_date = w.weather_date
)

select
    case_id,
    opened_ts,
    opened_date,
    weather_date,
    closed_ts,
    closed_date,
    updated_ts,
    updated_date,
    is_closed,
    resolution_seconds,
    {{ cast_dbl('resolution_seconds') }} / 3600.0 as resolution_hours,
    block_cnn,
    neighborhood_id,
    precinct_id,
    supervisor_district_num,
    {{ geo_surrogate_id('block_cnn', 'neighborhood_id', 'precinct_id', 'supervisor_district_num') }} as geo_id,
    tenant_id,
    status_description,
    agency_responsible,
    service_name,
    service_subtype,
    intake_source,
    normalized_address,
    latitude,
    longitude
from resolved
