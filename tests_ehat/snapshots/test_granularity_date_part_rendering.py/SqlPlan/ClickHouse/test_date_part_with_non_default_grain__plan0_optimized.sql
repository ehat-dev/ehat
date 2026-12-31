test_name: test_date_part_with_non_default_grain
test_filename: test_granularity_date_part_rendering.py
sql_engine: ClickHouse
---
WITH dim_users_rows AS (
  SELECT
    toYear(archived_at) AS metric_time__extract_year
    , toDayOfMonth(archived_at) AS metric_time__extract_day
    , 1 AS archived_users
  FROM ***************************.dim_users
)

, filtered_dim_users AS (
  SELECT
    archived_users AS __archived_users
    , metric_time__extract_year
  FROM dim_users_rows
  WHERE metric_time__extract_day = '2020-01-01'
)

SELECT
  metric_time__extract_year
  , SUM(__archived_users) AS archived_users
FROM filtered_dim_users
GROUP BY
  metric_time__extract_year
SETTINGS join_use_nulls = 1
