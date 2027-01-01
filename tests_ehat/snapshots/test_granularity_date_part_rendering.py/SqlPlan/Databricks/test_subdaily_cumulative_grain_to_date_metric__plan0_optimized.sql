test_name: test_subdaily_cumulative_grain_to_date_metric
test_filename: test_granularity_date_part_rendering.py
sql_engine: Databricks
---
-- Join Self Over Time Range
SELECT
  mf_time_spine_hour.ts AS metric_time__hour
  , SUM(simple_subdaily_metric_default_day_by_hour.__simple_subdaily_metric_default_day) AS subdaily_cumulative_grain_to_date_metric
FROM ***************************.mf_time_spine_hour
INNER JOIN (
  -- Read Elements From Semantic Model 'users_ds_source'
  -- Metric Time Dimension 'archived_at'
  SELECT
    DATE_TRUNC('hour', archived_at) AS metric_time__hour
    , SUM(1) AS __simple_subdaily_metric_default_day
  FROM ***************************.dim_users
  GROUP BY
    DATE_TRUNC('hour', archived_at)
) simple_subdaily_metric_default_day_by_hour
ON
  (
    simple_subdaily_metric_default_day_by_hour.metric_time__hour <= mf_time_spine_hour.ts
  ) AND (
    DATE_TRUNC('hour', simple_subdaily_metric_default_day_by_hour.metric_time__hour) = DATE_TRUNC('hour', mf_time_spine_hour.ts)
  )
GROUP BY
  mf_time_spine_hour.ts
