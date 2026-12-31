test_name: test_simple_fill_nulls_with_0_month
test_filename: test_fill_nulls_with_rendering.py
sql_engine: ClickHouse
---
WITH distinct_month AS (
  SELECT
    toStartOfMonth(ds) AS metric_time__month
  FROM ***************************.mf_time_spine
  GROUP BY
    toStartOfMonth(ds)
)

, fct_bookings_rows AS (
  SELECT
    toStartOfMonth(ds) AS metric_time__month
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
SETTINGS join_use_nulls = 1
