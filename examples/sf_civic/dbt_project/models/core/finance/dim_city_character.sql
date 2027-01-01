{{ config(materialized='table') }}

-- Only Budget and Spending/Revenue say which side a character is on; voucher-only characters are balance-sheet or withholding codes.
with labels as (
    {{ finance_code_dim(
        'character_code',
        ['character_name', 'revenue_or_spending'],
        [['stg_city_budget', ['character_name', 'revenue_or_spending']],
         ['stg_city_spending_revenue', ['character_name', 'revenue_or_spending']],
         ['stg_vendor_payments_monthly', ['character_name']]]
    ) }}
)

select
    character_code,
    character_name,
    coalesce(revenue_or_spending, 'Other') as account_side
from labels
