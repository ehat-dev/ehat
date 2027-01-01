test_name: test_derived_metric_with_offset_window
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

, bookings_by_day AS (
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
    mf_time_spine.ds AS metric_time__day
    , bookings_by_day.__bookings AS bookings_2_weeks_ago
  FROM ***************************.mf_time_spine
  INNER JOIN
    bookings_by_day
  ON
    mf_time_spine.ds - MAKE_INTERVAL(days => 14) = bookings_by_day.metric_time__day
)

, bookings_and_more_by_day AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(bookings_by_day.metric_time__day, bookings_2_weeks_ago_by_day.metric_time__day) AS metric_time__day
    , MAX(bookings_by_day.__bookings) AS bookings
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
