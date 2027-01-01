test_name: test_common_semantic_model
test_filename: test_query_rendering.py
sql_engine: Databricks
---
-- Read Elements From Semantic Model 'bookings_source'
-- Metric Time Dimension 'ds'
-- Select: ['__bookings', '__booking_value', 'metric_time__day']
-- Select: ['__bookings', '__booking_value', 'metric_time__day']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  DATE_TRUNC('day', ds) AS metric_time__day
  , SUM(1) AS bookings
  , SUM(booking_value) AS booking_value
FROM ***************************.fct_bookings bookings_source_src_28000
GROUP BY
  DATE_TRUNC('day', ds)
