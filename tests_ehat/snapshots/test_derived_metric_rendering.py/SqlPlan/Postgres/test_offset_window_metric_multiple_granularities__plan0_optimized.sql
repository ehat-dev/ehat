test_name: test_offset_window_metric_multiple_granularities
test_filename: test_derived_metric_rendering.py
docstring:
  Test a query where an offset window metric is queried with multiple granularities.
sql_engine: Postgres
---
WITH booking_value_by_day_month_and_year AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , DATE_TRUNC('month', ds) AS metric_time__month
    , DATE_TRUNC('year', ds) AS metric_time__year
    , SUM(booking_value) AS __booking_value
  FROM ***************************.fct_bookings
  GROUP BY
    DATE_TRUNC('day', ds)
    , DATE_TRUNC('month', ds)
    , DATE_TRUNC('year', ds)
)

, booking_value_by_day_month_and_year_2 AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine.ds AS metric_time__day
    , DATE_TRUNC('month', mf_time_spine.ds) AS metric_time__month
    , DATE_TRUNC('year', mf_time_spine.ds) AS metric_time__year
    , booking_value_by_day_month_and_year.__booking_value AS booking_value
  FROM ***************************.mf_time_spine
  INNER JOIN
    booking_value_by_day_month_and_year
  ON
    mf_time_spine.ds - MAKE_INTERVAL(weeks => 1) = booking_value_by_day_month_and_year.metric_time__day
)

, bookers_by_day_month_and_year AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , DATE_TRUNC('month', ds) AS metric_time__month
    , DATE_TRUNC('year', ds) AS metric_time__year
    , COUNT(DISTINCT guest_id) AS bookers
  FROM ***************************.fct_bookings
  GROUP BY
    DATE_TRUNC('day', ds)
    , DATE_TRUNC('month', ds)
    , DATE_TRUNC('year', ds)
)

, booking_value_and_bookers_by_day_and_more AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(booking_value_by_day_month_and_year_2.metric_time__day, bookers_by_day_month_and_year.metric_time__day) AS metric_time__day
    , COALESCE(booking_value_by_day_month_and_year_2.metric_time__month, bookers_by_day_month_and_year.metric_time__month) AS metric_time__month
    , COALESCE(booking_value_by_day_month_and_year_2.metric_time__year, bookers_by_day_month_and_year.metric_time__year) AS metric_time__year
    , MAX(booking_value_by_day_month_and_year_2.booking_value) AS booking_value
    , MAX(bookers_by_day_month_and_year.bookers) AS bookers
  FROM booking_value_by_day_month_and_year_2
  FULL OUTER JOIN
    bookers_by_day_month_and_year
  ON
    (
      booking_value_by_day_month_and_year_2.metric_time__day = bookers_by_day_month_and_year.metric_time__day
    ) AND (
      booking_value_by_day_month_and_year_2.metric_time__month = bookers_by_day_month_and_year.metric_time__month
    ) AND (
      booking_value_by_day_month_and_year_2.metric_time__year = bookers_by_day_month_and_year.metric_time__year
    )
  GROUP BY
    COALESCE(booking_value_by_day_month_and_year_2.metric_time__day, bookers_by_day_month_and_year.metric_time__day)
    , COALESCE(booking_value_by_day_month_and_year_2.metric_time__month, bookers_by_day_month_and_year.metric_time__month)
    , COALESCE(booking_value_by_day_month_and_year_2.metric_time__year, bookers_by_day_month_and_year.metric_time__year)
)

SELECT
  metric_time__day
  , metric_time__month
  , metric_time__year
  , booking_value * 0.05 / bookers AS booking_fees_last_week_per_booker_this_week
FROM booking_value_and_bookers_by_day_and_more
