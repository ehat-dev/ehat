{% set money = ['spending_budget', 'spending_actual', 'spending_remaining', 'revenue_budget', 'revenue_actual', 'vendor_paid_on_spending', 'nonprofit_paid_on_spending', 'total_salary', 'overtime', 'total_compensation'] %}

with ledger as (
    select
        fiscal_year, department_code,
        case when revenue_or_spending = 'Spending' then budget_amount else {{ dec_zero() }} end as spending_budget,
        {{ dec_zero() }} as spending_actual,
        case when revenue_or_spending = 'Revenue' then budget_amount else {{ dec_zero() }} end as revenue_budget,
        {{ dec_zero() }} as revenue_actual
    from {{ ref('fct_city_budget') }}
    where related_govt_units = 'NO' and ({{ sf_civic_as_of_cutoff() }} is null or fiscal_year_end_date <= {{ sf_civic_as_of_cutoff() }})
    union all
    select
        fiscal_year, department_code,
        {{ dec_zero() }},
        case when revenue_or_spending = 'Spending' then amount else {{ dec_zero() }} end,
        {{ dec_zero() }},
        case when revenue_or_spending = 'Revenue' then amount else {{ dec_zero() }} end
    from {{ ref('fct_city_spending_revenue') }}
    where related_govt_units = 'NO'
),
budget_actual as (
    select fiscal_year, department_code,
        sum(spending_budget) as spending_budget, sum(spending_actual) as spending_actual,
        sum(revenue_budget) as revenue_budget, sum(revenue_actual) as revenue_actual
    from ledger
    group by fiscal_year, department_code
),
vendor as (
    select v.fiscal_year as fiscal_year, v.department_code as department_code,
        sum(v.paid_amount) as vendor_paid_on_spending,
        sum(v.nonprofit_paid_amount) as nonprofit_paid_on_spending
    from {{ ref('fct_city_vendor_payments') }} v
    inner join {{ ref('dim_city_character') }} c on c.character_code = v.character_code
    where c.account_side = 'Spending' and v.related_govt_units = 'NO'
    group by v.fiscal_year, v.department_code
),
pay as (
    select fiscal_year, department_code,
        sum(total_salary) as total_salary, sum(overtime) as overtime, sum(total_compensation) as total_compensation
    from {{ ref('fct_city_employee_compensation') }}
    group by fiscal_year, department_code
),
department_years as (
    select fiscal_year, department_code from budget_actual
    union distinct
    select fiscal_year, department_code from vendor
    union distinct
    select fiscal_year, department_code from pay
),
expected as (
    select
        s.fiscal_year as fiscal_year,
        s.department_code as department_code,
        b.spending_budget as spending_budget,
        b.spending_actual as spending_actual,
        b.spending_budget - b.spending_actual as spending_remaining,
        b.revenue_budget as revenue_budget,
        b.revenue_actual as revenue_actual,
        v.vendor_paid_on_spending as vendor_paid_on_spending,
        v.nonprofit_paid_on_spending as nonprofit_paid_on_spending,
        p.total_salary as total_salary,
        p.overtime as overtime,
        p.total_compensation as total_compensation
    from department_years s
    left join budget_actual b on b.fiscal_year = s.fiscal_year and b.department_code = s.department_code
    left join vendor v on v.fiscal_year = s.fiscal_year and v.department_code = s.department_code
    left join pay p on p.fiscal_year = s.fiscal_year and p.department_code = s.department_code
)
select
    coalesce(e.fiscal_year, m.fiscal_year) as fiscal_year,
    coalesce(e.department_code, m.department_code) as department_code
from expected e
full outer join {{ ref('legacy_mart_finance_department_year') }} m
  on m.fiscal_year = e.fiscal_year and m.department_code = e.department_code
where e.department_code is null or m.department_code is null
{% for column in money %}
   or coalesce(e.{{ column }}, 0) <> coalesce(m.{{ column }}, 0)
   or (case when e.{{ column }} is null then 1 else 0 end) <> (case when m.{{ column }} is null then 1 else 0 end)
{% endfor %}
