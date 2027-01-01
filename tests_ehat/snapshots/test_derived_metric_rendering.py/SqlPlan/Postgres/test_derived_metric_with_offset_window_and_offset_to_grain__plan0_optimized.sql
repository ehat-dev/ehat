test_name: test_derived_metric_with_offset_window_and_offset_to_grain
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

, mf_time_spine_rows AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
)

, month_start_bookings_by_day AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine_rows.metric_time__day AS metric_time__day
    , bookings_by_day.__bookings AS month_start_bookings
  FROM mf_time_spine_rows
  INNER JOIN
    bookings_by_day
  ON
    DATE_TRUNC('month', mf_time_spine_rows.metric_time__day) = bookings_by_day.metric_time__day
)

, bookings_1_month_ago_by_day AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine_rows.metric_time__day AS metric_time__day
    , bookings_by_day.__bookings AS bookings_1_month_ago
  FROM mf_time_spine_rows
  INNER JOIN
    bookings_by_day
  ON
    mf_time_spine_rows.metric_time__day - MAKE_INTERVAL(months => 1) = bookings_by_day.metric_time__day
)

, month_start_bookings_and_more_by_day AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(month_start_bookings_by_day.metric_time__day, bookings_1_month_ago_by_day.metric_time__day) AS metric_time__day
    , MAX(month_start_bookings_by_day.month_start_bookings) AS month_start_bookings
    , MAX(bookings_1_month_ago_by_day.bookings_1_month_ago) AS bookings_1_month_ago
  FROM month_start_bookings_by_day
  FULL OUTER JOIN
    bookings_1_month_ago_by_day
  ON
    month_start_bookings_by_day.metric_time__day = bookings_1_month_ago_by_day.metric_time__day
  GROUP BY
    COALESCE(month_start_bookings_by_day.metric_time__day, bookings_1_month_ago_by_day.metric_time__day)
)

SELECT
  metric_time__day
  , month_start_bookings - bookings_1_month_ago AS bookings_month_start_compared_to_1_month_prior
FROM month_start_bookings_and_more_by_day
