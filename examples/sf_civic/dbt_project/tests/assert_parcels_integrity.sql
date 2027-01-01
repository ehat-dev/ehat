-- Checks each parcel against the sources by a different route than the model takes.
with address_pairs as (
    select distinct
        concat(tenant_id, '|', {{ parcel_normalize('parcel_number') }}) as parcel_join_key,
        block_cnn
    from {{ ref('dim_addresses') }}
    where {{ parcel_normalize('parcel_number') }} is not null
),
address_blocks as (
    select parcel_join_key, count(block_cnn) as block_count, min(block_cnn) as first_block_cnn
    from address_pairs
    group by parcel_join_key
),
-- A centroid can be shared. An address can supply a precinct only within its own tenant.
assignment_pairs as (
    select d.parcel_join_key as parcel_join_key, a.election_precinct_id as election_precinct_id
    from {{ ref('dim_parcels') }} d
    inner join {{ source('sf_civic_raw', '_sf_civic_precinct_assignments') }} a
        on a.point_kind = 'parcel' and d.parcel_number = a.point_key
    union distinct
    select
        concat(e.tenant_id, '|', {{ parcel_normalize('e.parcel_number') }}) as parcel_join_key,
        a.election_precinct_id as election_precinct_id
    from {{ ref('dim_addresses') }} e
    inner join {{ source('sf_civic_raw', '_sf_civic_precinct_assignments') }} a
        on a.point_kind = 'address' and {{ to_str('e.eas_address_id') }} = a.point_key
),
assignment_counts as (
    select parcel_join_key, count(*) as precinct_count, min(election_precinct_id) as first_precinct_id
    from assignment_pairs
    group by parcel_join_key
)

select 'key_or_format' as check_name, count(*) as bad_rows
from {{ ref('dim_parcels') }}
where parcel_join_key <> concat(tenant_id, '|', parcel_number)
   or not {{ property_is_parcel('parcel_number') }}
having count(*) > 0

union all

select 'address_flag' as check_name, count(*) as bad_rows
from {{ ref('dim_parcels') }} d
left join address_blocks a
    on d.parcel_join_key = a.parcel_join_key
where d.has_city_address <> case when a.parcel_join_key is not null then 1 else 0 end
having count(*) > 0

union all

select 'block_differs_from_addresses' as check_name, count(*) as bad_rows
from {{ ref('dim_parcels') }} d
inner join address_blocks a
    on d.parcel_join_key = a.parcel_join_key
where (a.block_count = 1 and coalesce(d.block_cnn, -1) <> a.first_block_cnn)
   or (a.block_count > 1 and d.block_cnn is not null)
having count(*) > 0

union all

select 'placeholder_block' as check_name, count(*) as bad_rows
from {{ ref('dim_parcels') }}
where parcel_number like '0000%'
having count(*) > 0

union all

-- The hierarchy row may be coarser than the parcel, never different from it.
select 'geo_contradicts_parcel' as check_name, count(*) as bad_rows
from {{ ref('dim_parcels') }} d
left join {{ ref('dim_geo_hierarchy') }} g
    on d.geo_id = g.geo_id
where g.geo_id is null
   or (g.block_cnn is not null and g.block_cnn <> coalesce(d.block_cnn, -1))
   or coalesce(g.neighborhood_id, '') <> coalesce(d.neighborhood_id, '')
   or (g.supervisor_district_num is not null and g.supervisor_district_num <> coalesce(d.supervisor_district_num, -1))
having count(*) > 0

union all

select 'election_precinct' as check_name, count(*) as bad_rows
from {{ ref('dim_parcels') }} d
left join assignment_counts a
    on d.parcel_join_key = a.parcel_join_key
left join {{ ref('dim_street_blocks') }} b
    on d.block_cnn = b.block_cnn
where coalesce(d.election_precinct_id, '') <> case
        when a.precinct_count = 1 then coalesce(a.first_precinct_id, '')
        when a.precinct_count > 1 then ''
        else coalesce(b.election_precinct_id, '')
    end
   or coalesce(d.election_precinct_source, '') <> case
        when a.precinct_count = 1 and a.first_precinct_id is not null then 'parcel'
        when a.precinct_count > 0 or b.election_precinct_id is null then ''
        else 'street_block'
    end
having count(*) > 0
