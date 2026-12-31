test_name: test_simple_metric_with_sub_daily_dimension
test_filename: test_granularity_date_part_rendering.py
sql_engine: BigQuery
---
SELECT
  user__archived_at__hour
  , SUM(__new_users) AS new_users
FROM (
  -- Read Elements From Semantic Model 'users_ds_source'
  -- Metric Time Dimension 'created_at'
  SELECT
    TIMESTAMP_TRUNC(archived_at, hour) AS user__archived_at__hour
    , 1 AS __new_users
  FROM ***************************.dim_users
) dim_users_rows
GROUP BY
  user__archived_at__hour
