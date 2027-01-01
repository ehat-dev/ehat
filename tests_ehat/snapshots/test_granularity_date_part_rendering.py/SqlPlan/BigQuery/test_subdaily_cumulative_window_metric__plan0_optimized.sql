test_name: test_subdaily_cumulative_window_metric
test_filename: test_granularity_date_part_rendering.py
sql_engine: BigQuery
---
-- Join Self Over Time Range
-- Select: ['__simple_subdaily_metric_default_day', 'metric_time__hour']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  subq_15.ts AS metric_time__hour
  , SUM(subq_13.__simple_subdaily_metric_default_day) AS subdaily_cumulative_window_metric
FROM ***************************.mf_time_spine_hour subq_15
INNER JOIN (
  -- Aggregate Inputs for Simple Metrics
  SELECT
    metric_time__hour
    , SUM(__simple_subdaily_metric_default_day) AS __simple_subdaily_metric_default_day
  FROM (
    -- Read Elements From Semantic Model 'users_ds_source'
    -- Metric Time Dimension 'archived_at'
    -- Select: ['__simple_subdaily_metric_default_day', 'metric_time__hour']
    SELECT
      TIMESTAMP_TRUNC(archived_at, hour) AS metric_time__hour
      , 1 AS __simple_subdaily_metric_default_day
    FROM ***************************.dim_users users_ds_source_src_28000
  ) subq_12
  GROUP BY
    metric_time__hour
) subq_13
ON
  (
    subq_13.metric_time__hour <= subq_15.ts
  ) AND (
    subq_13.metric_time__hour > DATE_SUB(CAST(subq_15.ts AS DATETIME), INTERVAL 3 hour)
  )
GROUP BY
  metric_time__hour
