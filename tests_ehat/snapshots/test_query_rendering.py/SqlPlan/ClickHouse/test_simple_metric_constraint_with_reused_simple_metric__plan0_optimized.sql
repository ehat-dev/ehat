test_name: test_simple_metric_constraint_with_reused_simple_metric
test_filename: test_query_rendering.py
sql_engine: ClickHouse
---
SELECT
  toStartOfDay(ds) AS metric_time__day
  , CAST(SUM(CASE
    WHEN is_instant
      THEN booking_value
  END) AS Nullable(Float64)) / CAST(NULLIF(SUM(booking_value), 0) AS Nullable(Float64)) AS instant_booking_value_ratio
FROM ***************************.fct_bookings
GROUP BY
  toStartOfDay(ds)
SETTINGS join_use_nulls = 1
