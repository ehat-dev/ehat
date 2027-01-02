{{ config(materialized='view') }}

select
    {{ finance_line_id(['fiscal_year', 'department_code', 'union_code', 'job_family_code', 'job_code']) }} as compensation_group_id,
    {{ to_int('fiscal_year') }} as fiscal_year,
    {{ finance_fiscal_year_end('fiscal_year') }} as fiscal_year_end_date,
    {{ finance_is_partial_fiscal_year('fiscal_year') }} as is_partial_fiscal_year,
    {{ norm_str('organization_group_code') }} as organization_group_code,
    {{ norm_str('organization_group') }} as organization_group_name,
    {{ norm_str('department_code') }} as department_code,
    {{ norm_str('department') }} as department_name,
    {{ norm_str('union_code') }} as union_code,
    {{ norm_str('union_name') }} as union_name,
    {{ norm_str('job_family_code') }} as job_family_code,
    {{ norm_str('job_family') }} as job_family_name,
    {{ norm_str('job_code') }} as job_code,
    {{ norm_str('job') }} as job_name,
    {{ to_int('source_row_count') }} as source_row_count,
    {{ to_int('headcount') }} as headcount,
    {{ to_int('job_assignment_count') }} as job_assignment_count,
    {{ to_dec('salaries', 18, 2) }} as salaries,
    {{ to_dec('overtime', 18, 2) }} as overtime,
    {{ to_dec('other_salaries', 18, 2) }} as other_salaries,
    {{ to_dec('total_salary', 18, 2) }} as total_salary,
    {{ to_dec('retirement', 18, 2) }} as retirement,
    {{ to_dec('health_and_dental', 18, 2) }} as health_and_dental,
    {{ to_dec('other_benefits', 18, 2) }} as other_benefits,
    {{ to_dec('total_benefits', 18, 2) }} as total_benefits,
    {{ to_dec('total_compensation', 18, 2) }} as total_compensation,
    {{ to_dec('hours', 18, 2) }} as hours
from {{ source('sf_civic_raw', 'raw_employee_compensation_agg') }}
where {{ finance_closed_for_replay('fiscal_year') }}
