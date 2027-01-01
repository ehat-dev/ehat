test_name: test_simple_metric_with_sub_daily_dimension
test_filename: test_granularity_date_part_rendering.py
sql_engine: Databricks
---
-- Read Elements From Semantic Model 'users_ds_source'
-- Metric Time Dimension 'created_at'
-- Select: ['__new_users', 'user__archived_at__hour']
-- Select: ['__new_users', 'user__archived_at__hour']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  DATE_TRUNC('hour', archived_at) AS user__archived_at__hour
  , SUM(1) AS new_users
FROM ***************************.dim_users users_ds_source_src_28000
GROUP BY
  DATE_TRUNC('hour', archived_at)
