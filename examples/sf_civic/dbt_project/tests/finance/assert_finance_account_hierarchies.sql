-- The dimensions keep one parent per code. That holds for the years loaded; before FY2019 objects and sub-objects moved.
{% set links = [
    ('department_code', 'organization_group_code', ['stg_city_budget', 'stg_city_spending_revenue', 'stg_vendor_payments_monthly', 'stg_employee_compensation_agg']),
    ('character_code', 'revenue_or_spending', ['stg_city_budget', 'stg_city_spending_revenue']),
    ('object_code', 'character_code', ['stg_city_budget', 'stg_city_spending_revenue', 'stg_vendor_payments_monthly']),
    ('sub_object_code', 'object_code', ['stg_city_budget', 'stg_city_spending_revenue']),
    ('fund_code', 'fund_type_code', ['stg_city_budget', 'stg_city_spending_revenue', 'stg_vendor_payments_monthly'])
] %}
{% for child, parent, models in links %}
select '{{ child }}' as level_name, code
from (
    {% for model in models %}
    select {{ child }} as code, {{ parent }} as parent_code from {{ ref(model) }}
    {% if not loop.last %}union all{% endif %}
    {% endfor %}
) as pairs
group by code
having count(distinct parent_code) <> 1
{% if not loop.last %}union all{% endif %}
{% endfor %}
