{{ config(materialized='incremental', unique_key='compensation_group_id') }}

select
    compensation_group_id,
    fiscal_year,
    fiscal_year_end_date,
    is_partial_fiscal_year,
    department_code,
    union_code,
    union_name,
    job_family_code,
    job_family_name,
    job_code,
    job_name,
    source_row_count,
    headcount,
    job_assignment_count,
    salaries,
    overtime,
    other_salaries,
    total_salary,
    retirement,
    health_and_dental,
    other_benefits,
    total_benefits,
    total_compensation,
    hours
from {{ ref('stg_employee_compensation_agg') }}
