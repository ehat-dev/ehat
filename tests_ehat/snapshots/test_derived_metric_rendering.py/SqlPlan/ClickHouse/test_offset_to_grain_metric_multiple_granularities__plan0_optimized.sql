test_name: test_offset_to_grain_metric_multiple_granularities
test_filename: test_derived_metric_rendering.py
docstring:
  Test a query where an offset to grain metric is queried with multiple granularities.
sql_engine: ClickHouse
---
WITH fct_bookings_rows AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , toStartOfMonth(ds) AS metric_time__month
    , toStartOfYear(ds) AS metric_time__year
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, bookings_by_day_month_and_year AS (
  SELECT
    metric_time__day
    , metric_time__month
    , metric_time__year
    , SUM(__bookings) AS __bookings
  FROM fct_bookings_rows
  GROUP BY
    metric_time__day
    , metric_time__month
    , metric_time__year
)

, bookings_start_of_month_by_day_month_and_year AS (
  SELECT
    mf_time_spine.ds AS metric_time__day
    , toStartOfMonth(mf_time_spine.ds) AS metric_time__month
    , toStartOfYear(mf_time_spine.ds) AS metric_time__year
    , bookings_by_day_month_and_year.__bookings AS bookings_start_of_month
  FROM ***************************.mf_time_spine
  INNER JOIN
    bookings_by_day_month_and_year
  ON
    toStartOfMonth(mf_time_spine.ds) = bookings_by_day_month_and_year.metric_time__day
)

SELECT
  metric_time__day
  , metric_time__month
  , metric_time__year
  , bookings_start_of_month AS bookings_at_start_of_month
FROM bookings_start_of_month_by_day_month_and_year
SETTINGS join_use_nulls = 1
