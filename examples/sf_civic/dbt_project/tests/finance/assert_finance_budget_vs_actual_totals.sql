with expected as (
    select fiscal_year, revenue_or_spending, sum(budget_amount) as budget_amount, {{ dec_zero() }} as actual_amount
    from {{ ref('stg_city_budget') }} where related_govt_units = 'NO' and ({{ sf_civic_as_of_cutoff() }} is null or fiscal_year_end_date <= {{ sf_civic_as_of_cutoff() }}) group by fiscal_year, revenue_or_spending
    union all
    select fiscal_year, revenue_or_spending, {{ dec_zero() }}, sum(amount)
    from {{ ref('stg_city_spending_revenue') }} where related_govt_units = 'NO' group by fiscal_year, revenue_or_spending
),
combined as (
    select fiscal_year, revenue_or_spending, sum(budget_amount) as budget_amount, sum(actual_amount) as actual_amount
    from expected group by fiscal_year, revenue_or_spending
),
fact as (
    select fiscal_year, revenue_or_spending, sum(budget_amount) as budget_amount, sum(actual_amount) as actual_amount
    from {{ ref('fct_city_budget_vs_actual') }} group by fiscal_year, revenue_or_spending
)
select c.fiscal_year, c.revenue_or_spending
from combined c
full outer join fact f
  on f.fiscal_year = c.fiscal_year and f.revenue_or_spending = c.revenue_or_spending
where f.fiscal_year is null or c.fiscal_year is null
   or f.budget_amount <> c.budget_amount or f.actual_amount <> c.actual_amount
