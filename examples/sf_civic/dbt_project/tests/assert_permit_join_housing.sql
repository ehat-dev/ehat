-- A completion links to a permit record only when one record of its tenant fits its permit number and parcel.
{{ permit_link_errors('fct_housing_production', 'completion_id', 'completion_id', 'parcel_number') }}
