test_name: test_simple_fill_nulls_with_0_metric_time
test_filename: test_fill_nulls_with_rendering.py
sql_engine: ClickHouse
---
WITH fct_bookings_rows AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , 1 AS __bookings_fill_nulls_with_0
  FROM ***************************.fct_bookings
)

, bookings_fill_nulls_with_0_by_day AS (
  SELECT
    metric_time__day
    , SUM(__bookings_fill_nulls_with_0) AS __bookings_fill_nulls_with_0
  FROM fct_bookings_rows
  GROUP BY
    metric_time__day
)

, bookings_fill_nulls_with_0_by_day_2 AS (
  SELECT
    mf_time_spine.ds AS metric_time__day
    , bookings_fill_nulls_with_0_by_day.__bookings_fill_nulls_with_0 AS __bookings_fill_nulls_with_0
  FROM ***************************.mf_time_spine
  LEFT OUTER JOIN
    bookings_fill_nulls_with_0_by_day
  ON
    mf_time_spine.ds = bookings_fill_nulls_with_0_by_day.metric_time__day
)

SELECT
  metric_time__day
  , COALESCE(__bookings_fill_nulls_with_0, 0) AS bookings_fill_nulls_with_0
FROM bookings_fill_nulls_with_0_by_day_2
SETTINGS join_use_nulls = 1
