test_name: test_common_semantic_model
test_filename: test_query_rendering.py
sql_engine: ClickHouse
---
SELECT
  metric_time__day
  , SUM(__bookings) AS bookings
  , SUM(__booking_value) AS booking_value
FROM (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , 1 AS __bookings
    , booking_value AS __booking_value
  FROM ***************************.fct_bookings
) fct_bookings_rows
GROUP BY
  metric_time__day
SETTINGS join_use_nulls = 1
