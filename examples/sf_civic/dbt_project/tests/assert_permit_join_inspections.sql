-- An inspection links to a permit record only when one record of its tenant fits its permit number and parcel.
{{ permit_link_errors('fct_building_inspections', 'inspection_id', 'permit_number', 'parcel_number') }}
