{{ config(materialized='table', schema='sf_civic_marts') }}

with budget_actual as (
    select
        fiscal_year,
        department_code,
        sum(case when revenue_or_spending = 'Spending' then budget_amount else {{ dec_zero() }} end) as spending_budget,
        sum(case when revenue_or_spending = 'Spending' then actual_amount else {{ dec_zero() }} end) as spending_actual,
        sum(case when revenue_or_spending = 'Revenue' then budget_amount else {{ dec_zero() }} end) as revenue_budget,
        sum(case when revenue_or_spending = 'Revenue' then actual_amount else {{ dec_zero() }} end) as revenue_actual
    from {{ ref('fct_city_budget_vs_actual') }}
    group by fiscal_year, department_code
),
vendor as (
    select
        fiscal_year,
        department_code,
        sum(paid_amount) as vendor_paid_on_spending,
        sum(nonprofit_paid_amount) as nonprofit_paid_on_spending
    from {{ ref('fct_city_vendor_payments') }}
    where account_side = 'Spending' and related_govt_units = 'NO'
    group by fiscal_year, department_code
),
pay as (
    select
        fiscal_year,
        department_code,
        sum(total_salary) as total_salary,
        sum(overtime) as overtime,
        sum(total_compensation) as total_compensation
    from {{ ref('fct_city_employee_compensation') }}
    group by fiscal_year, department_code
),
department_years as (
    select fiscal_year, department_code from budget_actual
    union distinct
    select fiscal_year, department_code from vendor
    union distinct
    select fiscal_year, department_code from pay
)

select
    s.fiscal_year as fiscal_year,
    s.department_code as department_code,
    d.department_name as department_name,
    d.organization_group_name as organization_group_name,
    {{ finance_is_partial_fiscal_year('s.fiscal_year') }} as is_partial_fiscal_year,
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
left join {{ ref('dim_city_department') }} d on d.department_code = s.department_code
left join budget_actual b on b.fiscal_year = s.fiscal_year and b.department_code = s.department_code
left join vendor v on v.fiscal_year = s.fiscal_year and v.department_code = s.department_code
left join pay p on p.fiscal_year = s.fiscal_year and p.department_code = s.department_code
