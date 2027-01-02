{{ config(materialized='table') }}

{{ finance_code_dim(
    'department_code',
    ['department_name', 'organization_group_code', 'organization_group_name'],
    [['stg_city_budget', ['department_name', 'organization_group_code', 'organization_group_name']], ['stg_city_spending_revenue', ['department_name', 'organization_group_code', 'organization_group_name']], ['stg_vendor_payments_monthly', ['department_name', 'organization_group_code', 'organization_group_name']], ['stg_employee_compensation_agg', ['department_name', 'organization_group_code', 'organization_group_name']]]
) }}
