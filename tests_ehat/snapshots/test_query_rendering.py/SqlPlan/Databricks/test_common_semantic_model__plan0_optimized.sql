test_name: test_common_semantic_model
test_filename: test_query_rendering.py
sql_engine: Databricks
---
-- Read Elements From Semantic Model 'bookings_source'
-- Metric Time Dimension 'ds'
SELECT
  DATE_TRUNC('day', ds) AS metric_time__day
  , SUM(1) AS bookings
  , SUM(booking_value) AS booking_value
FROM ***************************.fct_bookings
GROUP BY
  DATE_TRUNC('day', ds)
