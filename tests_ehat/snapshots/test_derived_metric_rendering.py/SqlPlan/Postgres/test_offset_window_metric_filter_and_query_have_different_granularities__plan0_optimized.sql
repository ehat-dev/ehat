test_name: test_offset_window_metric_filter_and_query_have_different_granularities
test_filename: test_derived_metric_rendering.py
docstring:
  Test a query where an offset window metric is queried with one granularity and filtered by a different one.
sql_engine: Postgres
---
WITH filtered_mf_time_spine AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
    , DATE_TRUNC('month', ds) AS metric_time__month
  FROM ***************************.mf_time_spine
  WHERE ds = '2020-01-01'
)

, booking_value_by_month AS (
  -- Join to Time Spine Dataset
  SELECT
    filtered_mf_time_spine.metric_time__month AS metric_time__month
    , SUM(fct_bookings.booking_value) AS booking_value
  FROM filtered_mf_time_spine
  INNER JOIN
    ***************************.fct_bookings
  ON
    filtered_mf_time_spine.metric_time__day - MAKE_INTERVAL(weeks => 1) = DATE_TRUNC('day', fct_bookings.ds)
  GROUP BY
    filtered_mf_time_spine.metric_time__month
)

, bookers_by_month AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('month', ds) AS metric_time__month
    , COUNT(DISTINCT guest_id) AS bookers
  FROM ***************************.fct_bookings
  WHERE DATE_TRUNC('day', ds) = '2020-01-01'
  GROUP BY
    DATE_TRUNC('month', ds)
)

, booking_value_and_bookers_by_month AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(booking_value_by_month.metric_time__month, bookers_by_month.metric_time__month) AS metric_time__month
    , MAX(booking_value_by_month.booking_value) AS booking_value
    , MAX(bookers_by_month.bookers) AS bookers
  FROM booking_value_by_month
  FULL OUTER JOIN
    bookers_by_month
  ON
    booking_value_by_month.metric_time__month = bookers_by_month.metric_time__month
  GROUP BY
    COALESCE(booking_value_by_month.metric_time__month, bookers_by_month.metric_time__month)
)

SELECT
  metric_time__month
  , booking_value * 0.05 / bookers AS booking_fees_last_week_per_booker_this_week
FROM booking_value_and_bookers_by_month
