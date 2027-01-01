test_name: test_cumulative_metric_grain_to_date
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query against a grain_to_date cumulative metric.
sql_engine: Databricks
---
-- Read Elements From Semantic Model 'revenue'
SELECT
  DATE_TRUNC('month', created_at) AS ds__month
  , SUM(revenue) AS revenue_mtd
FROM ***************************.fct_revenue
GROUP BY
  DATE_TRUNC('month', created_at)
