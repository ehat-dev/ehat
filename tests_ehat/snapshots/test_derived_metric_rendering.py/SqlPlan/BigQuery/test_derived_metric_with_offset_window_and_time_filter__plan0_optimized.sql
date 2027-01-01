test_name: test_derived_metric_with_offset_window_and_time_filter
test_filename: test_derived_metric_rendering.py
sql_engine: BigQuery
---
WITH bookings_by_day AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , SUM(1) AS bookings
  FROM ***************************.fct_bookings
  WHERE TIMESTAMP_TRUNC(ds, day) = '2020-01-01' or TIMESTAMP_TRUNC(ds, day) = '2020-01-14'
  GROUP BY
    metric_time__day
)

, filtered_mf_time_spine AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
  WHERE ds = '2020-01-01' or ds = '2020-01-14'
)

, bookings_by_day_2 AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , SUM(1) AS __bookings
  FROM ***************************.fct_bookings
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
    DATE_SUB(CAST(filtered_mf_time_spine.metric_time__day AS DATETIME), INTERVAL 14 day) = bookings_by_day_2.metric_time__day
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
    metric_time__day
)

SELECT
  metric_time__day
  , bookings - bookings_2_weeks_ago AS bookings_growth_2_weeks
FROM bookings_and_more_by_day
