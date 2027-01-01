test_name: test_date_part_with_non_default_grain
test_filename: test_granularity_date_part_rendering.py
sql_engine: ClickHouse
---
SELECT
  toYear(archived_at) AS metric_time__extract_year
  , SUM(1) AS archived_users
FROM ***************************.dim_users users_ds_source_src_28000
WHERE toDayOfMonth(archived_at) = '2020-01-01'
GROUP BY
  toYear(archived_at)
SETTINGS join_use_nulls = 1
