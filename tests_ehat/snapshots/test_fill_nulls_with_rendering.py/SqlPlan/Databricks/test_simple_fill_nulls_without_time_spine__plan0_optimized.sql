test_name: test_simple_fill_nulls_without_time_spine
test_filename: test_fill_nulls_with_rendering.py
sql_engine: Databricks
---
SELECT
  metric_time__day
  , COALESCE(__bookings_fill_nulls_with_0_without_time_spine, 0) AS bookings_fill_nulls_with_0_without_time_spine
FROM (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , SUM(1) AS __bookings_fill_nulls_with_0_without_time_spine
  FROM ***************************.fct_bookings
  GROUP BY
    DATE_TRUNC('day', ds)
) bookings_fill_nulls_with_0_without_time_spine_by_day
