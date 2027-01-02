-- The latest planting date dates the whole inventory, so one mistyped future date would move every tree.
{%- set last_day = var('sf_civic_as_of') or run_started_at.strftime('%Y-%m-%d') %}
select tree_id, planted_date
from {{ ref('fct_street_trees') }}
where planted_date > {{ to_dt("'" ~ last_day ~ "'") }}
   or planted_date < {{ to_dt("'1850-01-01'") }}
