{{ config(materialized='view') }}

-- ClickHouse reads an alias before a source column of the same name. Hashing the finished columns outside gives one key on every engine.
with typed as (
    select
        {{ to_int('fiscal_year') }} as fiscal_year,
        {{ finance_fiscal_year_end('fiscal_year') }} as fiscal_year_end_date,
        {{ finance_is_partial_fiscal_year('fiscal_year') }} as is_partial_fiscal_year,
        {{ norm_str('voucher_month') }} as voucher_month,
        upper({{ norm_str('related_govt_units') }}) as related_govt_units,
        {{ norm_str('organization_group_code') }} as organization_group_code,
        {{ norm_str('organization_group') }} as organization_group_name,
        {{ norm_str('department_code') }} as department_code,
        {{ norm_str('department') }} as department_name,
        coalesce({{ norm_str('program_code') }}, 'UNKNOWN') as program_code,
        coalesce({{ norm_str('program') }}, 'Unknown') as program_name,
        {{ norm_str('character_code') }} as character_code,
        {{ norm_str('character') }} as character_name,
        {{ norm_str('object_code') }} as object_code,
        {{ norm_str('object') }} as object_name,
        {{ norm_str('fund_type_code') }} as fund_type_code,
        {{ norm_str('fund_type') }} as fund_type_name,
        {{ norm_str('fund_code') }} as fund_code,
        {{ norm_str('fund') }} as fund_name,
        {{ norm_str('fund_category_code') }} as fund_category_code,
        {{ norm_str('fund_category') }} as fund_category_name,
        {{ to_int('voucher_line_count') }} as voucher_line_count,
        {{ to_int('voucher_count') }} as voucher_count,
        {{ to_int('vendor_count') }} as vendor_count,
        {{ to_dec('paid_amount', 18, 4) }} as paid_amount,
        {{ to_dec('pending_amount', 18, 4) }} as pending_amount,
        {{ to_dec('pending_retainage_amount', 18, 4) }} as pending_retainage_amount,
        {{ to_dec('credit_amount', 18, 4) }} as credit_amount,
        {{ to_dec('nonprofit_paid_amount', 18, 4) }} as nonprofit_paid_amount,
        {{ to_dec('contract_paid_amount', 18, 4) }} as contract_paid_amount
    from {{ source('sf_civic_raw', 'raw_vendor_payments_monthly') }}
)

select
    {{ finance_line_id(['fiscal_year', 'voucher_month', 'department_code', 'program_code', 'object_code', 'fund_code', 'fund_category_code']) }} as payment_group_id,
    typed.*
from typed
where {{ finance_year_has_begun('fiscal_year') }}
  and {{ finance_month_is_known('voucher_month') }}
