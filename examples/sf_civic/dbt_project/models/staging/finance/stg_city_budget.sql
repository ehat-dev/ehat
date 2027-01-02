{{ config(materialized='view') }}

select
    {{ finance_line_id(['fiscal_year', 'department_code', 'program_code', 'sub_object_code', 'fund_code', 'fund_category_code']) }} as budget_line_id,
    {{ to_int('fiscal_year') }} as fiscal_year,
    {{ finance_fiscal_year_end('fiscal_year') }} as fiscal_year_end_date,
    {{ finance_is_partial_fiscal_year('fiscal_year') }} as is_partial_fiscal_year,
    {{ norm_str('revenue_or_spending') }} as revenue_or_spending,
    {{ finance_related_govt_units(norm_str('fund_type_code')) }} as related_govt_units,
    {{ norm_str('organization_group_code') }} as organization_group_code,
    {{ norm_str('organization_group') }} as organization_group_name,
    {{ norm_str('department_code') }} as department_code,
    {{ norm_str('department') }} as department_name,
    {{ norm_str('program_code') }} as program_code,
    {{ norm_str('program') }} as program_name,
    {{ norm_str('character_code') }} as character_code,
    {{ norm_str('character') }} as character_name,
    {{ norm_str('object_code') }} as object_code,
    {{ norm_str('object') }} as object_name,
    {{ norm_str('sub_object_code') }} as sub_object_code,
    {{ norm_str('sub_object') }} as sub_object_name,
    {{ norm_str('fund_type_code') }} as fund_type_code,
    {{ norm_str('fund_type') }} as fund_type_name,
    {{ norm_str('fund_code') }} as fund_code,
    {{ norm_str('fund') }} as fund_name,
    {{ norm_str('fund_category_code') }} as fund_category_code,
    {{ norm_str('fund_category') }} as fund_category_name,
    {{ to_dec('budget', 18, 2) }} as budget_amount
from {{ source('sf_civic_raw', 'raw_city_budget') }}
where {{ finance_year_has_begun('fiscal_year') }}
