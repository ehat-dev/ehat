test_name: test_simple_metric_with_sub_daily_dimension
test_filename: test_granularity_date_part_rendering.py
sql_engine: BigQuery
---
-- Read Elements From Semantic Model 'users_ds_source'
-- Metric Time Dimension 'created_at'
SELECT
  TIMESTAMP_TRUNC(archived_at, hour) AS user__archived_at__hour
  , SUM(1) AS new_users
FROM ***************************.dim_users
GROUP BY
  user__archived_at__hour
