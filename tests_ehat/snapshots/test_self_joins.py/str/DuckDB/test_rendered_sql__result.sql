test_name: test_rendered_sql
test_filename: test_self_joins.py
docstring:
  Tests the SQL with a join to the employees, and then to the employees again for the manager.
sql_engine: DuckDB
---
-- Join Standard Outputs
-- Select: ['__deal_total', 'employee__manager__full_name']
-- Select: ['__deal_total', 'employee__manager__full_name']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Write to DataTable
WITH sma_10003_cte AS (
  -- Read Elements From Semantic Model 'employees'
  -- Metric Time Dimension 'hired'
  SELECT
    employee_id AS employee
    , manager_id AS manager
    , full_name
  FROM ***************************.self_join_employees employees_src_10000
)

SELECT
  subq_10.manager__full_name AS employee__manager__full_name
  , SUM(deals_src_10000.amount) AS deal_total
FROM ***************************.self_join_deals deals_src_10000
LEFT OUTER JOIN (
  -- Join Standard Outputs
  -- Select: ['manager__full_name', 'employee']
  SELECT
    subq_6.employee AS employee
    , subq_8.full_name AS manager__full_name
  FROM (
    -- Read From CTE For node_id=sma_10003
    SELECT
      employee
      , manager
    FROM sma_10003_cte
  ) subq_6
  LEFT OUTER JOIN (
    -- Read From CTE For node_id=sma_10003
    -- Select: [
    --   'full_name',
    --   'region',
    --   'employee__full_name',
    --   'employee__region',
    --   'hired__day',
    --   'hired__week',
    --   'hired__month',
    --   'hired__quarter',
    --   'hired__year',
    --   'hired__extract_year',
    --   'hired__extract_quarter',
    --   'hired__extract_month',
    --   'hired__extract_day',
    --   'hired__extract_dow',
    --   'hired__extract_doy',
    --   'employee__hired__day',
    --   'employee__hired__week',
    --   'employee__hired__month',
    --   'employee__hired__quarter',
    --   'employee__hired__year',
    --   'employee__hired__extract_year',
    --   'employee__hired__extract_quarter',
    --   'employee__hired__extract_month',
    --   'employee__hired__extract_day',
    --   'employee__hired__extract_dow',
    --   'employee__hired__extract_doy',
    --   'metric_time__day',
    --   'metric_time__week',
    --   'metric_time__month',
    --   'metric_time__quarter',
    --   'metric_time__year',
    --   'metric_time__extract_year',
    --   'metric_time__extract_quarter',
    --   'metric_time__extract_month',
    --   'metric_time__extract_day',
    --   'metric_time__extract_dow',
    --   'metric_time__extract_doy',
    --   'employee',
    --   'manager',
    --   'mentor',
    --   'department',
    --   'employee__manager',
    --   'employee__mentor',
    --   'employee__department',
    -- ]
    SELECT
      employee
      , full_name
    FROM sma_10003_cte
  ) subq_8
  ON
    subq_6.manager = subq_8.employee
) subq_10
ON
  deals_src_10000.owner_id = subq_10.employee
GROUP BY
  subq_10.manager__full_name
