test_name: test_simple_metric_constraint_with_reused_simple_metric
test_filename: test_query_rendering.py
sql_engine: Postgres
---
-- Read Elements From Semantic Model 'bookings_source'
-- Metric Time Dimension 'ds'
SELECT
  DATE_TRUNC('day', ds) AS metric_time__day
  , CAST(SUM(CASE
    WHEN is_instant
      THEN booking_value
  END) AS DOUBLE PRECISION) / CAST(NULLIF(SUM(booking_value), 0) AS DOUBLE PRECISION) AS instant_booking_value_ratio
FROM ***************************.fct_bookings
GROUP BY
  DATE_TRUNC('day', ds)
