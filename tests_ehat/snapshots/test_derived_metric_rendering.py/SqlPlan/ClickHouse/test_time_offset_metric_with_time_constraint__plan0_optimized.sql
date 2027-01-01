test_name: test_time_offset_metric_with_time_constraint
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
  WHERE toStartOfDay(ds) BETWEEN '2019-12-14' AND '2019-12-28'
  GROUP BY
    toStartOfDay(ds)
) bookings_by_day
ON
  addDays(mf_time_spine.ds, -5) = bookings_by_day.metric_time__day
WHERE mf_time_spine.ds BETWEEN '2019-12-19' AND '2020-01-02'
SETTINGS join_use_nulls = 1
