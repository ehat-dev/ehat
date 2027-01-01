test_name: test_subdaily_cumulative_grain_to_date_metric
test_filename: test_granularity_date_part_rendering.py
sql_engine: BigQuery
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
    TIMESTAMP_TRUNC(archived_at, hour) AS metric_time__hour
    , SUM(1) AS __simple_subdaily_metric_default_day
  FROM ***************************.dim_users
  GROUP BY
    metric_time__hour
) simple_subdaily_metric_default_day_by_hour
ON
  (
    simple_subdaily_metric_default_day_by_hour.metric_time__hour <= mf_time_spine_hour.ts
  ) AND (
    TIMESTAMP_TRUNC(simple_subdaily_metric_default_day_by_hour.metric_time__hour, hour) = TIMESTAMP_TRUNC(mf_time_spine_hour.ts, hour)
  )
GROUP BY
  metric_time__hour
