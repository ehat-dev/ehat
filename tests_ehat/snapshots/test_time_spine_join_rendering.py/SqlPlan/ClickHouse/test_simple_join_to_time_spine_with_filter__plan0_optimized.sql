test_name: test_simple_join_to_time_spine_with_filter
test_filename: test_time_spine_join_rendering.py
docstring:
  Test case where metric fills nulls and filter is not in group by. Should apply constraint once.
sql_engine: ClickHouse
---
WITH fct_bookings_rows AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , is_instant AS booking__is_instant
    , 1 AS bookings_fill_nulls_with_0
  FROM ***************************.fct_bookings
)

, filtered_fct_bookings AS (
  SELECT
    bookings_fill_nulls_with_0 AS __bookings_fill_nulls_with_0
    , metric_time__day
  FROM fct_bookings_rows
  WHERE booking__is_instant
)

, bookings_fill_nulls_with_0_by_day AS (
  SELECT
    metric_time__day
    , SUM(__bookings_fill_nulls_with_0) AS __bookings_fill_nulls_with_0
  FROM filtered_fct_bookings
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
