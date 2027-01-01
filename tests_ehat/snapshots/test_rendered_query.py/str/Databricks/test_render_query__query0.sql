test_name: test_render_query
test_filename: test_rendered_query.py
sql_engine: Databricks
---
SELECT
  metric_time__day
  , SUM(__bookings) AS bookings
FROM (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings
) fct_bookings_rows
GROUP BY
  metric_time__day
