test_name: test_cumulative_distinct_count_by_month_and_group
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests that rows are only joined to the days that can have the first value of a month.

  BigQuery groups by the names of selected columns, so each grouped column has to be selected with a name of its own.
sql_engine: Postgres
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , is_instant AS booking__is_instant
    , guest_id AS __bookers
  FROM ***************************.fct_bookings
)

, day_by_month_is_instant_and_has_no_rows AS (
  -- Find the First Times of Each Period
  SELECT
    MIN(mf_time_spine.ds) AS metric_time__day
    , DATE_TRUNC('month', mf_time_spine.ds) AS metric_time__month
    , fct_bookings_rows.booking__is_instant AS booking__is_instant
    , fct_bookings_rows.metric_time__day IS NULL AS _has_no_rows
  FROM ***************************.mf_time_spine
  LEFT OUTER JOIN
    fct_bookings_rows
  ON
    mf_time_spine.ds = fct_bookings_rows.metric_time__day
  GROUP BY
    DATE_TRUNC('month', mf_time_spine.ds)
    , fct_bookings_rows.booking__is_instant
    , fct_bookings_rows.metric_time__day IS NULL
)

, day_by_month AS (
  -- Remove Duplicate Times
  SELECT
    metric_time__day
    , metric_time__month
  FROM day_by_month_is_instant_and_has_no_rows
  GROUP BY
    metric_time__day
    , metric_time__month
)

, distinct_day AS (
  SELECT
    metric_time__day
  FROM fct_bookings_rows
  GROUP BY
    metric_time__day
)

, day_by_month_and_row_time AS (
  -- Match the First Times to the Times of Rows
  SELECT
    day_by_month.metric_time__day AS metric_time__day
    , day_by_month.metric_time__month AS metric_time__month
    , distinct_day.metric_time__day AS row_time
  FROM day_by_month
  INNER JOIN
    distinct_day
  ON
    (
      distinct_day.metric_time__day <= day_by_month.metric_time__day
    ) AND (
      distinct_day.metric_time__day > day_by_month.metric_time__day - MAKE_INTERVAL(days => 2)
    )
  GROUP BY
    day_by_month.metric_time__day
    , day_by_month.metric_time__month
    , distinct_day.metric_time__day
)

, every_two_days_bookers_by_day_month_and_more AS (
  -- Join Self Over Time Range
  SELECT
    day_by_month_and_row_time.metric_time__day AS metric_time__day
    , day_by_month_and_row_time.metric_time__month AS metric_time__month
    , fct_bookings_rows.booking__is_instant AS booking__is_instant
    , COUNT(DISTINCT fct_bookings_rows.__bookers) AS every_two_days_bookers
  FROM day_by_month_and_row_time
  INNER JOIN
    fct_bookings_rows
  ON
    day_by_month_and_row_time.row_time = fct_bookings_rows.metric_time__day
  GROUP BY
    day_by_month_and_row_time.metric_time__day
    , day_by_month_and_row_time.metric_time__month
    , fct_bookings_rows.booking__is_instant
)

, every_two_days_bookers_by_month_and_more AS (
  -- Window Function for Metric Re-aggregation
  SELECT
    metric_time__month
    , booking__is_instant
    , FIRST_VALUE(every_two_days_bookers) OVER (
      PARTITION BY
        booking__is_instant
        , metric_time__month
      ORDER BY metric_time__day
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS every_two_days_bookers
  FROM every_two_days_bookers_by_day_month_and_more
)

SELECT
  metric_time__month
  , booking__is_instant
  , every_two_days_bookers
FROM every_two_days_bookers_by_month_and_more
GROUP BY
  metric_time__month
  , booking__is_instant
  , every_two_days_bookers
