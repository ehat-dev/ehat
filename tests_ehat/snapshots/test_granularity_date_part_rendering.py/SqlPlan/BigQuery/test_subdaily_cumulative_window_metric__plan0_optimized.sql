test_name: test_subdaily_cumulative_window_metric
test_filename: test_granularity_date_part_rendering.py
sql_engine: BigQuery
---
-- Join Self Over Time Range
SELECT
  mf_time_spine_hour.ts AS metric_time__hour
  , SUM(simple_subdaily_metric_default_day_by_hour.__simple_subdaily_metric_default_day) AS subdaily_cumulative_window_metric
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
    simple_subdaily_metric_default_day_by_hour.metric_time__hour > DATE_SUB(CAST(mf_time_spine_hour.ts AS DATETIME), INTERVAL 3 hour)
  )
GROUP BY
  metric_time__hour
