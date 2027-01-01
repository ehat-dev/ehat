test_name: test_multiple_time_spines_in_query_for_cumulative_metric
test_filename: test_custom_granularity.py
sql_engine: BigQuery
---
-- Join Self Over Time Range
-- Join to Custom Granularity Dataset
-- Select: ['__simple_subdaily_metric_default_day', 'metric_time__alien_day', 'metric_time__hour']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  subq_17.alien_day AS metric_time__alien_day
  , subq_16.ts AS metric_time__hour
  , SUM(subq_14.__simple_subdaily_metric_default_day) AS subdaily_cumulative_window_metric
FROM ***************************.mf_time_spine_hour subq_16
INNER JOIN (
  -- Aggregate Inputs for Simple Metrics
  SELECT
    metric_time__hour
    , metric_time__day
    , SUM(__simple_subdaily_metric_default_day) AS __simple_subdaily_metric_default_day
  FROM (
    -- Read Elements From Semantic Model 'users_ds_source'
    -- Metric Time Dimension 'archived_at'
    -- Select: ['__simple_subdaily_metric_default_day', 'metric_time__day', 'metric_time__hour']
    SELECT
      TIMESTAMP_TRUNC(archived_at, hour) AS metric_time__hour
      , TIMESTAMP_TRUNC(archived_at, day) AS metric_time__day
      , 1 AS __simple_subdaily_metric_default_day
    FROM ***************************.dim_users users_ds_source_src_28000
  ) subq_13
  GROUP BY
    metric_time__hour
    , metric_time__day
) subq_14
ON
  (
    subq_14.metric_time__hour <= subq_16.ts
  ) AND (
    subq_14.metric_time__hour > DATE_SUB(CAST(subq_16.ts AS DATETIME), INTERVAL 3 hour)
  )
LEFT OUTER JOIN
  ***************************.mf_time_spine subq_17
ON
  TIMESTAMP_TRUNC(subq_16.ts, day) = subq_17.ds
GROUP BY
  metric_time__alien_day
  , metric_time__hour
