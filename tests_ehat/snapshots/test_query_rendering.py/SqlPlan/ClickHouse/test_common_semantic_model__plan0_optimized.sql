test_name: test_common_semantic_model
test_filename: test_query_rendering.py
sql_engine: ClickHouse
---
SELECT
  toStartOfDay(ds) AS metric_time__day
  , SUM(1) AS bookings
  , SUM(booking_value) AS booking_value
FROM ***************************.fct_bookings
GROUP BY
  toStartOfDay(ds)
SETTINGS join_use_nulls = 1
