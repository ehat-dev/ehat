-- A permit's parcel has the assessor's format, and a well-formed published block and lot are kept as they are.
select p.permit_record_id, p.parcel_number, s.assessor_block, s.assessor_lot
from {{ ref('fct_building_permits') }} p
inner join {{ ref('stg_building_permits') }} s
    on p.permit_record_id = s.permit_record_id
where (p.parcel_number is not null and not {{ property_is_parcel('p.parcel_number') }})
   or (
        {{ property_matches('s.assessor_block', '^[0-9]{4}[A-Z]?$') }}
        and s.assessor_block not like '0000%'
        and {{ property_matches('s.assessor_lot', '^[0-9]{3}[A-Z]?$') }}
        and coalesce(p.parcel_number, '') <> concat(s.assessor_block, s.assessor_lot)
   )
