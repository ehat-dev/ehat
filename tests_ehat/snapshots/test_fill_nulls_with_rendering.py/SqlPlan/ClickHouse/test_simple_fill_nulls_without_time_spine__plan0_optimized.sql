test_name: test_simple_fill_nulls_without_time_spine
test_filename: test_fill_nulls_with_rendering.py
sql_engine: ClickHouse
---
SELECT
  toStartOfDay(ds) AS metric_time__day
  , COALESCE(SUM(1), 0) AS bookings_fill_nulls_with_0_without_time_spine
FROM ***************************.fct_bookings
GROUP BY
  toStartOfDay(ds)
SETTINGS join_use_nulls = 1
