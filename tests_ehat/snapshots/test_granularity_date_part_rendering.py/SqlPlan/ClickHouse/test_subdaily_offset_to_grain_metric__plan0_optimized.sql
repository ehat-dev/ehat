test_name: test_subdaily_offset_to_grain_metric
test_filename: test_granularity_date_part_rendering.py
sql_engine: ClickHouse
---
SELECT
  mf_time_spine_hour.ts AS metric_time__hour
  , archived_users_by_hour.__archived_users AS subdaily_offset_grain_to_date_metric
FROM ***************************.mf_time_spine_hour
INNER JOIN (
  SELECT
    toStartOfHour(archived_at) AS metric_time__hour
    , SUM(1) AS __archived_users
  FROM ***************************.dim_users
  GROUP BY
    toStartOfHour(archived_at)
) archived_users_by_hour
ON
  toStartOfHour(mf_time_spine_hour.ts) = archived_users_by_hour.metric_time__hour
SETTINGS join_use_nulls = 1
