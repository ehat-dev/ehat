{{ config(materialized='table') }}

{{ finance_code_dim(
    'object_code',
    ['object_name', 'character_code'],
    [['stg_city_budget', ['object_name', 'character_code']], ['stg_city_spending_revenue', ['object_name', 'character_code']], ['stg_vendor_payments_monthly', ['object_name', 'character_code']]]
) }}
