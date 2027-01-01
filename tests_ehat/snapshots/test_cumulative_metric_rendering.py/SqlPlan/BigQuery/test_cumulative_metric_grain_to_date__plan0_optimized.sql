test_name: test_cumulative_metric_grain_to_date
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query against a grain_to_date cumulative metric.
sql_engine: BigQuery
---
-- Read Elements From Semantic Model 'revenue'
-- Metric Time Dimension 'ds'
SELECT
  TIMESTAMP_TRUNC(created_at, month) AS ds__month
  , SUM(revenue) AS revenue_mtd
FROM ***************************.fct_revenue
GROUP BY
  ds__month
