test_name: test_simple_query_with_date_part
test_filename: test_granularity_date_part_rendering.py
sql_engine: ClickHouse
---
SELECT
  toDayOfWeek(ds, 0) AS metric_time__extract_dow
  , SUM(1) AS bookings
FROM ***************************.fct_bookings bookings_source_src_28000
GROUP BY
  toDayOfWeek(ds, 0)
SETTINGS join_use_nulls = 1
