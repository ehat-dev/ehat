test_name: test_simple_fill_nulls_with_0_with_non_metric_time
test_filename: test_fill_nulls_with_rendering.py
sql_engine: Databricks
---
-- Read Elements From Semantic Model 'bookings_source'
-- Metric Time Dimension 'ds'
SELECT
  DATE_TRUNC('day', paid_at) AS booking__paid_at__day
  , COALESCE(SUM(1), 0) AS bookings_fill_nulls_with_0
FROM ***************************.fct_bookings
GROUP BY
  DATE_TRUNC('day', paid_at)
