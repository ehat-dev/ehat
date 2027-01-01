test_name: test_nested_offsets_with_where_constraint
test_filename: test_derived_metric_rendering.py
sql_engine: BigQuery
---
WITH mf_time_spine_rows AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
)

, fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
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
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine_rows.metric_time__day AS metric_time__day
    , bookings_by_day.__bookings AS bookings
  FROM mf_time_spine_rows
  INNER JOIN
    bookings_by_day
  ON
    DATE_SUB(CAST(mf_time_spine_rows.metric_time__day AS DATETIME), INTERVAL 5 day) = bookings_by_day.metric_time__day
)

, bookings_offset_once_by_day AS (
  SELECT
    metric_time__day
    , 2 * bookings AS bookings_offset_once
  FROM bookings_by_day_2
)

, bookings_offset_once_by_day_2 AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine_rows.metric_time__day AS metric_time__day
    , bookings_offset_once_by_day.bookings_offset_once AS bookings_offset_once
  FROM mf_time_spine_rows
  INNER JOIN
    bookings_offset_once_by_day
  ON
    DATE_SUB(CAST(mf_time_spine_rows.metric_time__day AS DATETIME), INTERVAL 2 day) = bookings_offset_once_by_day.metric_time__day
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
