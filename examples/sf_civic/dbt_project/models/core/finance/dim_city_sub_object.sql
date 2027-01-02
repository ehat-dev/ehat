{{ config(materialized='table') }}

{{ finance_code_dim(
    'sub_object_code',
    ['sub_object_name', 'object_code'],
    [['stg_city_budget', ['sub_object_name', 'object_code']], ['stg_city_spending_revenue', ['sub_object_name', 'object_code']]]
) }}
