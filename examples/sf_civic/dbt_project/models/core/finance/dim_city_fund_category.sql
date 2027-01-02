{{ config(materialized='table') }}

{{ finance_code_dim(
    'fund_category_code',
    ['fund_category_name'],
    [['stg_city_budget', ['fund_category_name']], ['stg_city_spending_revenue', ['fund_category_name']], ['stg_vendor_payments_monthly', ['fund_category_name']]]
) }}
