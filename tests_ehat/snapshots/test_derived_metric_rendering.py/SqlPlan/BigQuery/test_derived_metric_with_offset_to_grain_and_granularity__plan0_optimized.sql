test_name: test_derived_metric_with_offset_to_grain_and_granularity
test_filename: test_derived_metric_rendering.py
sql_engine: BigQuery
---
WITH bookings_by_week AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, isoweek) AS metric_time__week
    , SUM(1) AS bookings
  FROM ***************************.fct_bookings
  GROUP BY
    metric_time__week
)

, fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, bookings_at_start_of_month_by_week AS (
  -- Join to Time Spine Dataset
  SELECT
    TIMESTAMP_TRUNC(mf_time_spine.ds, isoweek) AS metric_time__week
    , SUM(fct_bookings_rows.__bookings) AS bookings_at_start_of_month
  FROM ***************************.mf_time_spine
  INNER JOIN
    fct_bookings_rows
  ON
    TIMESTAMP_TRUNC(mf_time_spine.ds, month) = fct_bookings_rows.metric_time__day
  WHERE TIMESTAMP_TRUNC(mf_time_spine.ds, isoweek) = mf_time_spine.ds
  GROUP BY
    metric_time__week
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
    metric_time__week
)

SELECT
  metric_time__week
  , bookings - bookings_at_start_of_month AS bookings_growth_since_start_of_month
FROM bookings_and_more_by_week
