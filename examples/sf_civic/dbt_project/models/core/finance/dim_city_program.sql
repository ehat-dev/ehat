{{ config(materialized='table') }}

{{ finance_code_dim(
    'program_code',
    ['program_name'],
    [['stg_city_budget', ['program_name']], ['stg_city_spending_revenue', ['program_name']], ['stg_vendor_payments_monthly', ['program_name']]]
) }}
