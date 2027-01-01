test_name: test_simple_fill_nulls_with_0_with_non_metric_time
test_filename: test_fill_nulls_with_rendering.py
sql_engine: BigQuery
---
-- Read Elements From Semantic Model 'bookings_source'
-- Metric Time Dimension 'ds'
SELECT
  TIMESTAMP_TRUNC(paid_at, day) AS booking__paid_at__day
  , COALESCE(SUM(1), 0) AS bookings_fill_nulls_with_0
FROM ***************************.fct_bookings
GROUP BY
  booking__paid_at__day
