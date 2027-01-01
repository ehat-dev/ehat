test_name: test_derived_metric_with_month_dimension_and_offset_window
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
WITH distinct_month AS (
  SELECT
    toStartOfMonth(ds) AS metric_time__month
  FROM ***************************.mf_time_spine
  GROUP BY
    toStartOfMonth(ds)
)

, bookings_monthly_by_month AS (
  SELECT
    toStartOfMonth(ds) AS metric_time__month
    , SUM(bookings_monthly) AS __bookings_monthly
  FROM ***************************.fct_bookings_extended_monthly
  GROUP BY
    toStartOfMonth(ds)
)

, bookings_last_month_by_month AS (
  SELECT
    distinct_month.metric_time__month AS metric_time__month
    , bookings_monthly_by_month.__bookings_monthly AS bookings_last_month
  FROM distinct_month
  INNER JOIN
    bookings_monthly_by_month
  ON
    addMonths(distinct_month.metric_time__month, -1) = bookings_monthly_by_month.metric_time__month
)

SELECT
  metric_time__month
  , bookings_last_month AS bookings_last_month
FROM bookings_last_month_by_month
SETTINGS join_use_nulls = 1
