{{ config(materialized='incremental', unique_key='payment_group_id') }}

select
    v.payment_group_id,
    v.fiscal_year,
    v.fiscal_year_end_date,
    v.is_partial_fiscal_year,
    v.voucher_month,
    v.related_govt_units,
    v.department_code,
    v.program_code,
    v.character_code,
    v.object_code,
    v.fund_code,
    v.fund_category_code,
    c.account_side,
    v.voucher_line_count,
    v.voucher_count,
    v.vendor_count,
    v.paid_amount,
    v.pending_amount,
    v.pending_retainage_amount,
    v.credit_amount,
    v.nonprofit_paid_amount,
    v.contract_paid_amount
from {{ ref('stg_vendor_payments_monthly') }} v
left join {{ ref('dim_city_character') }} c on c.character_code = v.character_code
