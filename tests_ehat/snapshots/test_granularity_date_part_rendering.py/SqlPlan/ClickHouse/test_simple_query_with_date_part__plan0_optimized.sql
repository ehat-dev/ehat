test_name: test_simple_query_with_date_part
test_filename: test_granularity_date_part_rendering.py
sql_engine: ClickHouse
---
SELECT
  metric_time__extract_dow
  , SUM(__bookings) AS bookings
FROM (
  SELECT
    toDayOfWeek(ds, 0) AS metric_time__extract_dow
    , 1 AS __bookings
  FROM ***************************.fct_bookings
) fct_bookings_rows
GROUP BY
  metric_time__extract_dow
SETTINGS join_use_nulls = 1
