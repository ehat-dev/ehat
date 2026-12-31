test_name: test_derived_offset_metric_with_one_input_metric
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
WITH fct_bookings_rows AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, bookings_by_day AS (
  SELECT
    metric_time__day
    , SUM(__bookings) AS __bookings
  FROM fct_bookings_rows
  GROUP BY
    metric_time__day
)

, bookings_5_days_ago_by_day AS (
  SELECT
    mf_time_spine.ds AS metric_time__day
    , bookings_by_day.__bookings AS bookings_5_days_ago
  FROM ***************************.mf_time_spine
  INNER JOIN
    bookings_by_day
  ON
    addDays(mf_time_spine.ds, -5) = bookings_by_day.metric_time__day
)

SELECT
  metric_time__day
  , bookings_5_days_ago AS bookings_5_day_lag
FROM bookings_5_days_ago_by_day
SETTINGS join_use_nulls = 1
