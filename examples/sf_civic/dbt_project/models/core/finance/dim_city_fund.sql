{{ config(materialized='table') }}

{{ finance_code_dim(
    'fund_code',
    ['fund_name', 'fund_type_code', 'fund_type_name'],
    [['stg_city_budget', ['fund_name', 'fund_type_code', 'fund_type_name']], ['stg_city_spending_revenue', ['fund_name', 'fund_type_code', 'fund_type_name']], ['stg_vendor_payments_monthly', ['fund_name', 'fund_type_code', 'fund_type_name']]]
) }}
