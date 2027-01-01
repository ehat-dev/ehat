test_name: test_derived_metric_with_month_dimension_and_offset_window
test_filename: test_derived_metric_rendering.py
sql_engine: Postgres
---
WITH distinct_month AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    DATE_TRUNC('month', ds) AS metric_time__month
  FROM ***************************.mf_time_spine
  GROUP BY
    DATE_TRUNC('month', ds)
)

, bookings_monthly_by_month AS (
  -- Read Elements From Semantic Model 'monthly_bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('month', ds) AS metric_time__month
    , SUM(bookings_monthly) AS __bookings_monthly
  FROM ***************************.fct_bookings_extended_monthly
  GROUP BY
    DATE_TRUNC('month', ds)
)

, bookings_last_month_by_month AS (
  -- Join to Time Spine Dataset
  SELECT
    distinct_month.metric_time__month AS metric_time__month
    , bookings_monthly_by_month.__bookings_monthly AS bookings_last_month
  FROM distinct_month
  INNER JOIN
    bookings_monthly_by_month
  ON
    distinct_month.metric_time__month - MAKE_INTERVAL(months => 1) = bookings_monthly_by_month.metric_time__month
)

SELECT
  metric_time__month
  , bookings_last_month AS bookings_last_month
FROM bookings_last_month_by_month
