test_name: test_render_query
test_filename: test_rendered_query.py
sql_engine: BigQuery
---
-- Read Elements From Semantic Model 'bookings_source'
-- Metric Time Dimension 'ds'
SELECT
  TIMESTAMP_TRUNC(ds, day) AS metric_time__day
  , SUM(1) AS bookings
FROM ***************************.fct_bookings
GROUP BY
  metric_time__day
