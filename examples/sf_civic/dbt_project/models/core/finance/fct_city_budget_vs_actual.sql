{{ config(materialized='incremental', unique_key='budget_vs_actual_id') }}

select
    budget_vs_actual_id,
    fiscal_year,
    fiscal_year_end_date,
    is_partial_fiscal_year,
    department_code,
    character_code,
    revenue_or_spending,
    budget_amount,
    actual_amount
from {{ ref('int_city_budget_vs_actual') }}
