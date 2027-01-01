test_name: test_nested_offsets_with_where_constraint
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
WITH mf_time_spine_rows AS (
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
)

, fct_bookings_rows AS (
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

, bookings_by_day_2 AS (
  SELECT
    mf_time_spine_rows.metric_time__day AS metric_time__day
    , bookings_by_day.__bookings AS bookings
  FROM mf_time_spine_rows
  INNER JOIN
    bookings_by_day
  ON
    addDays(mf_time_spine_rows.metric_time__day, -5) = bookings_by_day.metric_time__day
)

, bookings_offset_once_by_day AS (
  SELECT
    metric_time__day
    , 2 * bookings AS bookings_offset_once
  FROM bookings_by_day_2
)

, bookings_offset_once_by_day_2 AS (
  SELECT
    mf_time_spine_rows.metric_time__day AS metric_time__day
    , bookings_offset_once_by_day.bookings_offset_once AS bookings_offset_once
  FROM mf_time_spine_rows
  INNER JOIN
    bookings_offset_once_by_day
  ON
    addDays(mf_time_spine_rows.metric_time__day, -2) = bookings_offset_once_by_day.metric_time__day
)

, filtered_bookings_offset_once_by_day AS (
  SELECT
    metric_time__day
    , bookings_offset_once
  FROM bookings_offset_once_by_day_2
  WHERE metric_time__day = '2020-01-12' or metric_time__day = '2020-01-13'
)

SELECT
  metric_time__day
  , 2 * bookings_offset_once AS bookings_offset_twice
FROM filtered_bookings_offset_once_by_day
SETTINGS join_use_nulls = 1
