test_name: test_simple_fill_nulls_with_0_metric_time
test_filename: test_fill_nulls_with_rendering.py
sql_engine: ClickHouse
---
SELECT
  mf_time_spine.ds AS metric_time__day
  , COALESCE(bookings_fill_nulls_with_0_by_day.__bookings_fill_nulls_with_0, 0) AS bookings_fill_nulls_with_0
FROM ***************************.mf_time_spine
LEFT OUTER JOIN (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , SUM(1) AS __bookings_fill_nulls_with_0
  FROM ***************************.fct_bookings
  GROUP BY
    toStartOfDay(ds)
) bookings_fill_nulls_with_0_by_day
ON
  mf_time_spine.ds = bookings_fill_nulls_with_0_by_day.metric_time__day
SETTINGS join_use_nulls = 1
