test_name: test_render_query
test_filename: test_rendered_query.py
sql_engine: ClickHouse
---
SELECT
  toStartOfDay(ds) AS metric_time__day
  , SUM(1) AS bookings
FROM ***************************.fct_bookings bookings_source_src_10000
GROUP BY
  toStartOfDay(ds)
SETTINGS join_use_nulls = 1
