-- A replay shows no voucher month with a day after sf_civic_as_of, no fiscal year that starts after it, and no fiscal
-- year that ends after it as complete.
select distinct 'voucher month' as problem, v.voucher_month as detail
from {{ ref('fct_city_vendor_payments') }} v
inner join {{ ref('dim_time_spine') }} s
  on v.voucher_month = substr({{ to_str('s.date_day') }}, 1, 7)
where s.date_day > {{ sf_civic_as_of_cutoff() }}
{% for model in ['fct_city_budget', 'fct_city_spending_revenue', 'fct_city_budget_vs_actual', 'fct_city_vendor_payments', 'fct_city_employee_compensation'] %}
union all
select distinct '{{ model }} year not begun' as problem, {{ to_str('f.fiscal_year') }} as detail
from {{ ref(model) }} f
cross join (select fiscal_year from {{ ref('dim_time_spine') }} where date_day = {{ sf_civic_as_of_cutoff() }}) c
where f.fiscal_year > c.fiscal_year
union all
select distinct '{{ model }} year shown as complete' as problem, {{ to_str('fiscal_year') }} as detail
from {{ ref(model) }}
where fiscal_year_end_date > {{ sf_civic_as_of_cutoff() }}
{% if model in ['fct_city_budget', 'fct_city_vendor_payments'] %}
  and is_partial_fiscal_year = 0
{% endif %}
{% endfor %}
