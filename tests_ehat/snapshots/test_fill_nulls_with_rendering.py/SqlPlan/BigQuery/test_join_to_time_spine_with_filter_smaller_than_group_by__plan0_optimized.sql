test_name: test_join_to_time_spine_with_filter_smaller_than_group_by
test_filename: test_fill_nulls_with_rendering.py
sql_engine: BigQuery
---
-- Join to Time Spine Dataset
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  subq_23.metric_time__day AS metric_time__day
  , subq_18.__archived_users_join_to_time_spine AS archived_users_join_to_time_spine
FROM (
  -- Read From Time Spine 'mf_time_spine_hour'
  -- Change Column Aliases
  -- Select: ['metric_time__day', 'metric_time__hour']
  -- Constrain Output with WHERE
  -- Select: ['metric_time__day']
  SELECT
    TIMESTAMP_TRUNC(ts, day) AS metric_time__day
  FROM ***************************.mf_time_spine_hour time_spine_src_28005
  WHERE (
    ts > '2020-01-01 00:09:00'
  ) AND (
    TIMESTAMP_TRUNC(ts, day) = '2020-01-01'
  )
  GROUP BY
    metric_time__day
) subq_23
LEFT OUTER JOIN (
  -- Read Elements From Semantic Model 'users_ds_source'
  -- Metric Time Dimension 'archived_at'
  -- Select: ['__archived_users_join_to_time_spine', 'metric_time__day', 'metric_time__hour']
  -- Constrain Output with WHERE
  -- Select: ['__archived_users_join_to_time_spine', 'metric_time__day']
  -- Aggregate Inputs for Simple Metrics
  SELECT
    TIMESTAMP_TRUNC(archived_at, day) AS metric_time__day
    , SUM(1) AS __archived_users_join_to_time_spine
  FROM ***************************.dim_users users_ds_source_src_28000
  WHERE (
    TIMESTAMP_TRUNC(archived_at, hour) > '2020-01-01 00:09:00'
  ) AND (
    TIMESTAMP_TRUNC(archived_at, day) = '2020-01-01'
  )
  GROUP BY
    metric_time__day
) subq_18
ON
  subq_23.metric_time__day = subq_18.metric_time__day
