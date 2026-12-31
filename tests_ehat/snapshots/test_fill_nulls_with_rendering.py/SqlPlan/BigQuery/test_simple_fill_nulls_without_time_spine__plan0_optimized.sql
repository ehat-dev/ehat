test_name: test_simple_fill_nulls_without_time_spine
test_filename: test_fill_nulls_with_rendering.py
sql_engine: BigQuery
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , 1 AS __bookings_fill_nulls_with_0_without_time_spine
  FROM ***************************.fct_bookings
)

, bookings_fill_nulls_with_0_without_time_spine_by_day AS (
  SELECT
    metric_time__day
    , SUM(__bookings_fill_nulls_with_0_without_time_spine) AS __bookings_fill_nulls_with_0_without_time_spine
  FROM fct_bookings_rows
  GROUP BY
    metric_time__day
)

SELECT
  metric_time__day
  , COALESCE(__bookings_fill_nulls_with_0_without_time_spine, 0) AS bookings_fill_nulls_with_0_without_time_spine
FROM bookings_fill_nulls_with_0_without_time_spine_by_day
