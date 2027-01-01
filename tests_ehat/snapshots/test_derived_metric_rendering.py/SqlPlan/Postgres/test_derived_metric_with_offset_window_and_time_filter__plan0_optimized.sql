test_name: test_derived_metric_with_offset_window_and_time_filter
test_filename: test_derived_metric_rendering.py
sql_engine: Postgres
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, fct_bookings_rows_2 AS (
  SELECT
    metric_time__day
    , __bookings AS bookings
  FROM fct_bookings_rows
)

, bookings_by_day AS (
  SELECT
    metric_time__day
    , SUM(bookings) AS bookings
  FROM fct_bookings_rows_2
  WHERE metric_time__day = '2020-01-01' or metric_time__day = '2020-01-14'
  GROUP BY
    metric_time__day
)

, mf_time_spine_rows AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
)

, filtered_mf_time_spine AS (
  SELECT
    metric_time__day
  FROM mf_time_spine_rows
  WHERE metric_time__day = '2020-01-01' or metric_time__day = '2020-01-14'
)

, bookings_by_day_2 AS (
  SELECT
    metric_time__day
    , SUM(__bookings) AS __bookings
  FROM fct_bookings_rows
  GROUP BY
    metric_time__day
)

, bookings_2_weeks_ago_by_day AS (
  -- Join to Time Spine Dataset
  SELECT
    filtered_mf_time_spine.metric_time__day AS metric_time__day
    , bookings_by_day_2.__bookings AS bookings_2_weeks_ago
  FROM filtered_mf_time_spine
  INNER JOIN
    bookings_by_day_2
  ON
    filtered_mf_time_spine.metric_time__day - MAKE_INTERVAL(days => 14) = bookings_by_day_2.metric_time__day
)

, bookings_and_more_by_day AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(bookings_by_day.metric_time__day, bookings_2_weeks_ago_by_day.metric_time__day) AS metric_time__day
    , MAX(bookings_by_day.bookings) AS bookings
    , MAX(bookings_2_weeks_ago_by_day.bookings_2_weeks_ago) AS bookings_2_weeks_ago
  FROM bookings_by_day
  FULL OUTER JOIN
    bookings_2_weeks_ago_by_day
  ON
    bookings_by_day.metric_time__day = bookings_2_weeks_ago_by_day.metric_time__day
  GROUP BY
    COALESCE(bookings_by_day.metric_time__day, bookings_2_weeks_ago_by_day.metric_time__day)
)

SELECT
  metric_time__day
  , bookings - bookings_2_weeks_ago AS bookings_growth_2_weeks
FROM bookings_and_more_by_day
