select compensation_group_id
from {{ ref('fct_city_employee_compensation') }}
where salaries + overtime + other_salaries <> total_salary
   or retirement + health_and_dental + other_benefits <> total_benefits
   or total_salary + total_benefits <> total_compensation
