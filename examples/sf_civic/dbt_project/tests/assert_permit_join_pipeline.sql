-- A pipeline project links to a permit record only when one record of its tenant fits its permit number and parcel.
{{ permit_link_errors('fct_development_pipeline', 'project_key', 'permit_number', 'parcel_number') }}
