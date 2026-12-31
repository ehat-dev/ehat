test_name: test_simple_fill_nulls_with_0_month
test_filename: test_fill_nulls_with_rendering.py
sql_engine: Databricks
---
WITH distinct_month AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    DATE_TRUNC('month', ds) AS metric_time__month
  FROM ***************************.mf_time_spine
  GROUP BY
    DATE_TRUNC('month', ds)
)

, fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('month', ds) AS metric_time__month
    , 1 AS __bookings_fill_nulls_with_0
  FROM ***************************.fct_bookings
)

, bookings_fill_nulls_with_0_by_month AS (
  SELECT
    metric_time__month
    , SUM(__bookings_fill_nulls_with_0) AS __bookings_fill_nulls_with_0
  FROM fct_bookings_rows
  GROUP BY
    metric_time__month
)

, bookings_fill_nulls_with_0_by_month_2 AS (
  -- Join to Time Spine Dataset
  SELECT
    distinct_month.metric_time__month AS metric_time__month
    , bookings_fill_nulls_with_0_by_month.__bookings_fill_nulls_with_0 AS __bookings_fill_nulls_with_0
  FROM distinct_month
  LEFT OUTER JOIN
    bookings_fill_nulls_with_0_by_month
  ON
    distinct_month.metric_time__month = bookings_fill_nulls_with_0_by_month.metric_time__month
)

SELECT
  metric_time__month
  , COALESCE(__bookings_fill_nulls_with_0, 0) AS bookings_fill_nulls_with_0
FROM bookings_fill_nulls_with_0_by_month_2
