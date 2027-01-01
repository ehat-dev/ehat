test_name: test_derived_offset_metric_with_one_input_metric
test_filename: test_derived_metric_rendering.py
sql_engine: Databricks
---
-- Join to Time Spine Dataset
SELECT
  mf_time_spine.ds AS metric_time__day
  , bookings_by_day.__bookings AS bookings_5_day_lag
FROM ***************************.mf_time_spine
INNER JOIN (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , SUM(1) AS __bookings
  FROM ***************************.fct_bookings
  GROUP BY
    DATE_TRUNC('day', ds)
) bookings_by_day
ON
  DATEADD(day, -5, mf_time_spine.ds) = bookings_by_day.metric_time__day
