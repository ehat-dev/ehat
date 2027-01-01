-- A repeated or malformed key would multiply or drop rows in every join to the lookup.
select
    'repeated or missing key' as check_name,
    point_kind,
    count(*) as bad_rows
from (
    select point_kind, point_key
    from {{ source('sf_civic_raw', '_sf_civic_precinct_assignments') }}
    group by point_kind, point_key
    having count(*) > 1 or point_key is null or point_kind is null
) d
group by point_kind
union all
select
    'unusable row' as check_name,
    a.point_kind as point_kind,
    count(*) as bad_rows
from {{ source('sf_civic_raw', '_sf_civic_precinct_assignments') }} a
left join {{ ref('dim_street_blocks') }} b
    on a.point_key = {{ to_str('b.block_cnn') }}
left join {{ ref('dim_addresses') }} d
    on a.point_key = {{ to_str('d.eas_address_id') }}
left join {{ ref('dim_election_precincts') }} p
    on a.election_precinct_id = p.election_precinct_id
where coalesce(a.point_kind, '') not in ('block', 'parcel', 'address')
   or (a.election_precinct_id is not null and p.election_precinct_id is null)
   or (a.election_precinct_id is null) <> (a.assignment_method like '%_outside' or a.assignment_method like '%_ambiguous')
   or (a.point_kind = 'address' and d.eas_address_id is null)
   or coalesce(a.assignment_method, '') = ''
   or (a.point_kind = 'block' and b.block_cnn is null)
   or (a.point_kind = 'parcel' and not {{ property_is_parcel("coalesce(a.point_key, '')") }})
group by a.point_kind
