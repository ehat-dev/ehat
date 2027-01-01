test_name: test_nested_fill_nulls_without_time_spine
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
SELECT
  metric_time__day
  , 3 * (2 * COALESCE(__bookings_fill_nulls_with_0_without_time_spine, 0)) AS nested_fill_nulls_without_time_spine
FROM (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , SUM(1) AS __bookings_fill_nulls_with_0_without_time_spine
  FROM ***************************.fct_bookings
  GROUP BY
    toStartOfDay(ds)
) bookings_fill_nulls_with_0_without_time_spine_by_day
SETTINGS join_use_nulls = 1
