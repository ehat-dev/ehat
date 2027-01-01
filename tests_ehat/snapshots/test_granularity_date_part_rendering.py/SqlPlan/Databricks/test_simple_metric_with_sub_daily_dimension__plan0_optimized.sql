test_name: test_simple_metric_with_sub_daily_dimension
test_filename: test_granularity_date_part_rendering.py
sql_engine: Databricks
---
-- Read Elements From Semantic Model 'users_ds_source'
-- Metric Time Dimension 'created_at'
SELECT
  DATE_TRUNC('hour', archived_at) AS user__archived_at__hour
  , SUM(1) AS new_users
FROM ***************************.dim_users
GROUP BY
  DATE_TRUNC('hour', archived_at)
