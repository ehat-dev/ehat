test_name: test_simple_join_to_time_spine
test_filename: test_time_spine_join_rendering.py
sql_engine: ClickHouse
---
SELECT
  mf_time_spine.ds AS metric_time__day
  , bookings_join_to_time_spine_by_day.__bookings_join_to_time_spine AS bookings_join_to_time_spine
FROM ***************************.mf_time_spine
LEFT OUTER JOIN (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , SUM(1) AS __bookings_join_to_time_spine
  FROM ***************************.fct_bookings
  GROUP BY
    toStartOfDay(ds)
) bookings_join_to_time_spine_by_day
  ON mf_time_spine.ds = bookings_join_to_time_spine_by_day.metric_time__day
SETTINGS join_use_nulls = 1
