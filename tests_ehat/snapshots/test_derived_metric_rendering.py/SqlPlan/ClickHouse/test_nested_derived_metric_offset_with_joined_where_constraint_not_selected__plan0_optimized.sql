test_name: test_nested_derived_metric_offset_with_joined_where_constraint_not_selected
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
    , is_instant AS booking__is_instant
    , 1 AS bookings
  FROM ***************************.fct_bookings
)

, filtered_fct_bookings AS (
  SELECT
    bookings AS __bookings
    , metric_time__day
  FROM fct_bookings_rows
  WHERE booking__is_instant
)

, bookings_by_day AS (
  SELECT
    metric_time__day
    , SUM(__bookings) AS __bookings
  FROM filtered_fct_bookings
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

SELECT
  metric_time__day
  , 2 * bookings_offset_once AS bookings_offset_twice
FROM bookings_offset_once_by_day_2
SETTINGS join_use_nulls = 1
