-- The budget takes its related-unit flag from the fund type; the two sources with a working flag must agree with that rule.
{% for model in ['stg_city_spending_revenue', 'stg_vendor_payments_monthly'] %}
select distinct '{{ model }}' as model_name, fund_type_code, related_govt_units
from {{ ref(model) }}
where coalesce({{ finance_related_govt_units('fund_type_code') }}, 'UNKNOWN') <> coalesce(related_govt_units, 'MISSING')
{% if not loop.last %}union all{% endif %}
{% endfor %}
