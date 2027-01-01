test_name: test_min_max_metric_time
test_filename: test_query_rendering.py
docstring:
  Tests a plan to get the min & max distinct values of metric_time.
sql_engine: BigQuery
---
-- Calculate min and max
SELECT
  MIN(metric_time__day) AS metric_time__day__min
  , MAX(metric_time__day) AS metric_time__day__max
FROM (
  -- Read From Time Spine 'mf_time_spine'
  -- Metric Time Dimension 'ds'
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
  GROUP BY
    metric_time__day
) distinct_day
