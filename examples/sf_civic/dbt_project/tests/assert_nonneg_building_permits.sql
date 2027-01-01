select permit_record_id, estimated_cost_usd, effective_cost_usd
from {{ ref('fct_building_permits') }}
where estimated_cost_usd < 0 or effective_cost_usd < 0
