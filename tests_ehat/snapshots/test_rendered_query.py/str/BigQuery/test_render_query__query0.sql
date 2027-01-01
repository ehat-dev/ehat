test_name: test_render_query
test_filename: test_rendered_query.py
sql_engine: BigQuery
---
-- Read Elements From Semantic Model 'bookings_source'
-- Metric Time Dimension 'ds'
-- Select: ['__bookings', 'metric_time__day']
-- Select: ['__bookings', 'metric_time__day']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  TIMESTAMP_TRUNC(ds, day) AS metric_time__day
  , SUM(1) AS bookings
FROM ***************************.fct_bookings bookings_source_src_10000
GROUP BY
  metric_time__day
