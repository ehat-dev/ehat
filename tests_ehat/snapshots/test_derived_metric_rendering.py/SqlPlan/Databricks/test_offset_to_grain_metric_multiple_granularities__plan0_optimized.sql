test_name: test_offset_to_grain_metric_multiple_granularities
test_filename: test_derived_metric_rendering.py
docstring:
  Test a query where an offset to grain metric is queried with multiple granularities.
sql_engine: Databricks
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , DATE_TRUNC('month', ds) AS metric_time__month
    , DATE_TRUNC('year', ds) AS metric_time__year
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
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine.ds AS metric_time__day
    , DATE_TRUNC('month', mf_time_spine.ds) AS metric_time__month
    , DATE_TRUNC('year', mf_time_spine.ds) AS metric_time__year
    , bookings_by_day_month_and_year.__bookings AS bookings_start_of_month
  FROM ***************************.mf_time_spine
  INNER JOIN
    bookings_by_day_month_and_year
  ON
    DATE_TRUNC('month', mf_time_spine.ds) = bookings_by_day_month_and_year.metric_time__day
)

SELECT
  metric_time__day
  , metric_time__month
  , metric_time__year
  , bookings_start_of_month AS bookings_at_start_of_month
FROM bookings_start_of_month_by_day_month_and_year
