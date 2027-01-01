-- A funnel row covers every record of its permit number and tenant, so it links only when there is a single one.
{{ permit_link_errors('fct_permit_inspection_funnel', 'permit_tenant_id', 'permit_number') }}
