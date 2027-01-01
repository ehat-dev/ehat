test_name: test_cumulative_metric_no_window
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query where there is a windowless cumulative metric to compute.
sql_engine: BigQuery
---
-- Read Elements From Semantic Model 'revenue'
-- Metric Time Dimension 'ds'
SELECT
  TIMESTAMP_TRUNC(created_at, month) AS ds__month
  , SUM(revenue) AS revenue_all_time
FROM ***************************.fct_revenue
GROUP BY
  ds__month
