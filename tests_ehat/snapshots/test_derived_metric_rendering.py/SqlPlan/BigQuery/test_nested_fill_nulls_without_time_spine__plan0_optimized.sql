test_name: test_nested_fill_nulls_without_time_spine
test_filename: test_derived_metric_rendering.py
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

, bookings_fill_nulls_with_0_without_time_spine_by_day_2 AS (
  SELECT
    metric_time__day
    , COALESCE(__bookings_fill_nulls_with_0_without_time_spine, 0) AS bookings_fill_nulls_with_0_without_time_spine
  FROM bookings_fill_nulls_with_0_without_time_spine_by_day
)

, twice_bookings_fill_nulls_with_0_without_time_spine_by_day AS (
  SELECT
    metric_time__day
    , 2 * bookings_fill_nulls_with_0_without_time_spine AS twice_bookings_fill_nulls_with_0_without_time_spine
  FROM bookings_fill_nulls_with_0_without_time_spine_by_day_2
)

SELECT
  metric_time__day
  , 3 * twice_bookings_fill_nulls_with_0_without_time_spine AS nested_fill_nulls_without_time_spine
FROM twice_bookings_fill_nulls_with_0_without_time_spine_by_day
