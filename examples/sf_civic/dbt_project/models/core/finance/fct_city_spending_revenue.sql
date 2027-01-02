{{ config(materialized='incremental', unique_key='actual_line_id') }}

select
    actual_line_id,
    fiscal_year,
    fiscal_year_end_date,
    is_partial_fiscal_year,
    revenue_or_spending,
    related_govt_units,
    department_code,
    program_code,
    character_code,
    object_code,
    sub_object_code,
    fund_code,
    fund_category_code,
    amount
from {{ ref('stg_city_spending_revenue') }}
