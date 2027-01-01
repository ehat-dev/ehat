test_name: test_simple_metric_with_sub_daily_dimension
test_filename: test_granularity_date_part_rendering.py
sql_engine: ClickHouse
---
SELECT
  toStartOfHour(archived_at) AS user__archived_at__hour
  , SUM(1) AS new_users
FROM ***************************.dim_users users_ds_source_src_28000
GROUP BY
  toStartOfHour(archived_at)
SETTINGS join_use_nulls = 1
