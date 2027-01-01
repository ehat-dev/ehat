test_name: test_derived_offset_metric_with_one_input_metric
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
SELECT
  mf_time_spine.ds AS metric_time__day
  , bookings_by_day.__bookings AS bookings_5_day_lag
FROM ***************************.mf_time_spine
INNER JOIN (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , SUM(1) AS __bookings
  FROM ***************************.fct_bookings
  GROUP BY
    toStartOfDay(ds)
) bookings_by_day
ON
  addDays(mf_time_spine.ds, -5) = bookings_by_day.metric_time__day
SETTINGS join_use_nulls = 1
