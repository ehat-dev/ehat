test_name: test_offset_to_grain_metric_filter_and_query_have_different_granularities
test_filename: test_derived_metric_rendering.py
docstring:
  Test a query where an offset to grain metric is queried with one granularity and filtered by a different one.
sql_engine: ClickHouse
---
WITH mf_time_spine_rows AS (
  SELECT
    ds AS metric_time__day
    , toStartOfMonth(ds) AS metric_time__month
  FROM ***************************.mf_time_spine
)

, filtered_mf_time_spine AS (
  SELECT
    metric_time__month
  FROM mf_time_spine_rows
  WHERE metric_time__day = '2020-01-01'
)

, distinct_month AS (
  SELECT
    metric_time__month
  FROM filtered_mf_time_spine
  GROUP BY
    metric_time__month
)

, fct_bookings_rows AS (
  SELECT
    toStartOfMonth(ds) AS metric_time__month
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, bookings_by_month AS (
  SELECT
    metric_time__month
    , SUM(__bookings) AS __bookings
  FROM fct_bookings_rows
  GROUP BY
    metric_time__month
)

, bookings_start_of_month_by_month AS (
  SELECT
    distinct_month.metric_time__month AS metric_time__month
    , bookings_by_month.__bookings AS bookings_start_of_month
  FROM distinct_month
  INNER JOIN
    bookings_by_month
  ON
    toStartOfMonth(distinct_month.metric_time__month) = bookings_by_month.metric_time__month
)

SELECT
  metric_time__month
  , bookings_start_of_month AS bookings_at_start_of_month
FROM bookings_start_of_month_by_month
SETTINGS join_use_nulls = 1
