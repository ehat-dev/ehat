test_name: test_render_query
test_filename: test_rendered_query.py
sql_engine: BigQuery
---
SELECT
  metric_time__day
  , SUM(__bookings) AS bookings
FROM (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings
) fct_bookings_rows
GROUP BY
  metric_time__day
