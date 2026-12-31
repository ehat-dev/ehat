test_name: test_cumulative_metric
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a basic cumulative metric query.
sql_engine: Databricks
---
-- Read Elements From Semantic Model 'revenue'
-- Metric Time Dimension 'ds'
SELECT
  DATE_TRUNC('day', created_at) AS ds__day
  , SUM(revenue) AS trailing_2_months_revenue
FROM ***************************.fct_revenue
GROUP BY
  DATE_TRUNC('day', created_at)
