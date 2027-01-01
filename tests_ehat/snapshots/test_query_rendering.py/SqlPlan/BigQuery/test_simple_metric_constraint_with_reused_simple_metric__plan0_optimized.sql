test_name: test_simple_metric_constraint_with_reused_simple_metric
test_filename: test_query_rendering.py
sql_engine: BigQuery
---
-- Read Elements From Semantic Model 'bookings_source'
-- Metric Time Dimension 'ds'
SELECT
  TIMESTAMP_TRUNC(ds, day) AS metric_time__day
  , CAST(SUM(CASE
    WHEN is_instant
      THEN booking_value
  END) AS FLOAT64) / CAST(NULLIF(SUM(booking_value), 0) AS FLOAT64) AS instant_booking_value_ratio
FROM ***************************.fct_bookings
GROUP BY
  metric_time__day
