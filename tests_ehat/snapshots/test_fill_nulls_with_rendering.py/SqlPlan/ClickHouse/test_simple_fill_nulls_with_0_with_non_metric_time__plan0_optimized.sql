test_name: test_simple_fill_nulls_with_0_with_non_metric_time
test_filename: test_fill_nulls_with_rendering.py
sql_engine: ClickHouse
---
SELECT
  booking__paid_at__day
  , COALESCE(__bookings_fill_nulls_with_0, 0) AS bookings_fill_nulls_with_0
FROM (
  SELECT
    toStartOfDay(paid_at) AS booking__paid_at__day
    , SUM(1) AS __bookings_fill_nulls_with_0
  FROM ***************************.fct_bookings
  GROUP BY
    toStartOfDay(paid_at)
) bookings_fill_nulls_with_0_by_day
SETTINGS join_use_nulls = 1
