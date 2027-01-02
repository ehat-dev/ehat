{{ config(materialized='incremental', unique_key='budget_vs_actual_id') }}

-- Each side is summed to department x character before they meet: at line level most rows have no partner.
with lines as (
    select
        fiscal_year, fiscal_year_end_date, is_partial_fiscal_year, department_code, character_code, revenue_or_spending,
        budget_amount, {{ dec_zero() }} as actual_amount
    from {{ ref('stg_city_budget') }}
    -- The standalone budget remains available, but comparing it with an unobserved zero would misstate utilization.
    where related_govt_units = 'NO' and {{ finance_closed_for_replay('fiscal_year') }}
    union all
    select
        fiscal_year, fiscal_year_end_date, is_partial_fiscal_year, department_code, character_code, revenue_or_spending,
        {{ dec_zero() }} as budget_amount, amount as actual_amount
    from {{ ref('stg_city_spending_revenue') }}
    where related_govt_units = 'NO'
)

select
    {{ md5_hex("concat(" ~ to_str('fiscal_year') ~ ", '|', department_code, '|', character_code, '|', revenue_or_spending)") }} as budget_vs_actual_id,
    fiscal_year,
    fiscal_year_end_date,
    is_partial_fiscal_year,
    department_code,
    character_code,
    revenue_or_spending,
    sum(budget_amount) as budget_amount,
    sum(actual_amount) as actual_amount
from lines
group by
    fiscal_year, fiscal_year_end_date, is_partial_fiscal_year, department_code, character_code, revenue_or_spending
