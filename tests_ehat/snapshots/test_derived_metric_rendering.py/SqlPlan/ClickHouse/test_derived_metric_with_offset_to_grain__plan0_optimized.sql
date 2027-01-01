test_name: test_derived_metric_with_offset_to_grain
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
WITH fct_bookings_rows AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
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

, bookings_at_start_of_month_by_day AS (
  SELECT
    mf_time_spine.ds AS metric_time__day
    , bookings_by_day.__bookings AS bookings_at_start_of_month
  FROM ***************************.mf_time_spine
  INNER JOIN
    bookings_by_day
  ON
    toStartOfMonth(mf_time_spine.ds) = bookings_by_day.metric_time__day
)

, bookings_and_more_by_day AS (
  SELECT
    COALESCE(bookings_by_day.metric_time__day, bookings_at_start_of_month_by_day.metric_time__day) AS metric_time__day
    , MAX(bookings_by_day.__bookings) AS bookings
    , MAX(bookings_at_start_of_month_by_day.bookings_at_start_of_month) AS bookings_at_start_of_month
  FROM bookings_by_day
  FULL OUTER JOIN
    bookings_at_start_of_month_by_day
  ON
    bookings_by_day.metric_time__day = bookings_at_start_of_month_by_day.metric_time__day
  GROUP BY
    COALESCE(bookings_by_day.metric_time__day, bookings_at_start_of_month_by_day.metric_time__day)
)

SELECT
  metric_time__day
  , bookings - bookings_at_start_of_month AS bookings_growth_since_start_of_month
FROM bookings_and_more_by_day
SETTINGS join_use_nulls = 1
