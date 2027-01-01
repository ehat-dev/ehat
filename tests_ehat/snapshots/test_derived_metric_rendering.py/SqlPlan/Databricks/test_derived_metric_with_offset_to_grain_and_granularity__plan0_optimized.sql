test_name: test_derived_metric_with_offset_to_grain_and_granularity
test_filename: test_derived_metric_rendering.py
sql_engine: Databricks
---
WITH bookings_by_week AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('week', ds) AS metric_time__week
    , SUM(1) AS bookings
  FROM ***************************.fct_bookings
  GROUP BY
    DATE_TRUNC('week', ds)
)

, fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, bookings_at_start_of_month_by_week AS (
  -- Join to Time Spine Dataset
  SELECT
    DATE_TRUNC('week', mf_time_spine.ds) AS metric_time__week
    , SUM(fct_bookings_rows.__bookings) AS bookings_at_start_of_month
  FROM ***************************.mf_time_spine
  INNER JOIN
    fct_bookings_rows
  ON
    DATE_TRUNC('month', mf_time_spine.ds) = fct_bookings_rows.metric_time__day
  WHERE DATE_TRUNC('week', mf_time_spine.ds) = mf_time_spine.ds
  GROUP BY
    DATE_TRUNC('week', mf_time_spine.ds)
)

, bookings_and_more_by_week AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(bookings_by_week.metric_time__week, bookings_at_start_of_month_by_week.metric_time__week) AS metric_time__week
    , MAX(bookings_by_week.bookings) AS bookings
    , MAX(bookings_at_start_of_month_by_week.bookings_at_start_of_month) AS bookings_at_start_of_month
  FROM bookings_by_week
  FULL OUTER JOIN
    bookings_at_start_of_month_by_week
  ON
    bookings_by_week.metric_time__week = bookings_at_start_of_month_by_week.metric_time__week
  GROUP BY
    COALESCE(bookings_by_week.metric_time__week, bookings_at_start_of_month_by_week.metric_time__week)
)

SELECT
  metric_time__week
  , bookings - bookings_at_start_of_month AS bookings_growth_since_start_of_month
FROM bookings_and_more_by_week
