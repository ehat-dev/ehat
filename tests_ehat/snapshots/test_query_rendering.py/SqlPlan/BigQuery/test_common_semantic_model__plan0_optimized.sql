test_name: test_common_semantic_model
test_filename: test_query_rendering.py
sql_engine: BigQuery
---
-- Read Elements From Semantic Model 'bookings_source'
-- Metric Time Dimension 'ds'
SELECT
  TIMESTAMP_TRUNC(ds, day) AS metric_time__day
  , SUM(1) AS bookings
  , SUM(booking_value) AS booking_value
FROM ***************************.fct_bookings
GROUP BY
  metric_time__day
