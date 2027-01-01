-- Check both sources independently. Parcels with the same footprint often share one city address.
with address_parcels as (
    select distinct e.tenant_id, {{ parcel_normalize('e.parcel_number') }} as parcel_number
    from {{ ref('dim_addresses') }} e
    where {{ parcel_normalize('e.parcel_number') }} is not null
),
centroids as (
    select parcel_number
    from {{ ref('stg_parcel_locations') }}
    where latitude is not null and longitude is not null
      and {{ property_is_parcel('parcel_number') }}
),
assigned as (
    select point_key, election_precinct_id
    from {{ source('sf_civic_raw', '_sf_civic_precinct_assignments') }}
    where point_kind = 'parcel'
),
shares as (
    select
        'address parcels with a precinct' as check_name,
        0.99 as min_share,
        count(a.election_precinct_id) as good_rows,
        count(*) as all_rows
    from address_parcels d
    cross join (select count(*) as precincts from {{ ref('dim_election_precincts') }}) p
    left join {{ ref('dim_parcels') }} a
        on d.tenant_id = a.tenant_id and d.parcel_number = a.parcel_number
    where p.precincts > 0
    union all
    select
        'parcel centroids with a precinct' as check_name,
        0.99 as min_share,
        count(a.election_precinct_id) as good_rows,
        count(*) as all_rows
    from centroids c
    cross join (select count(*) as precincts from {{ ref('dim_election_precincts') }}) p
    left join assigned a
        on c.parcel_number = a.point_key
    where p.precincts > 0
    union all
    select
        'assigned centroids in the source and precinct list' as check_name,
        1.0 as min_share,
        count(case when c.parcel_number is not null and p.election_precinct_id is not null then 1 end) as good_rows,
        count(*) as all_rows
    from assigned a
    left join centroids c
        on a.point_key = c.parcel_number
    left join {{ ref('dim_election_precincts') }} p
        on a.election_precinct_id = p.election_precinct_id
    where a.election_precinct_id is not null
)
select check_name, min_share, good_rows, all_rows
from shares
where good_rows < min_share * all_rows
