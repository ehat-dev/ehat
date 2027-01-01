test_name: test_join_to_time_spine_with_filter_smaller_than_group_by
test_filename: test_fill_nulls_with_rendering.py
sql_engine: ClickHouse
---
WITH distinct_day AS (
  SELECT
    toStartOfDay(ts) AS metric_time__day
  FROM ***************************.mf_time_spine_hour
  WHERE (ts > '2020-01-01 00:09:00') AND (toStartOfDay(ts) = '2020-01-01')
  GROUP BY
    toStartOfDay(ts)
)

, archived_users_join_to_time_spine_by_day AS (
  SELECT
    toStartOfDay(archived_at) AS metric_time__day
    , SUM(1) AS __archived_users_join_to_time_spine
  FROM ***************************.dim_users
  WHERE (
    toStartOfHour(archived_at) > '2020-01-01 00:09:00'
  ) AND (
    toStartOfDay(archived_at) = '2020-01-01'
  )
  GROUP BY
    toStartOfDay(archived_at)
)

SELECT
  distinct_day.metric_time__day AS metric_time__day
  , archived_users_join_to_time_spine_by_day.__archived_users_join_to_time_spine AS archived_users_join_to_time_spine
FROM distinct_day
LEFT OUTER JOIN
  archived_users_join_to_time_spine_by_day
ON
  distinct_day.metric_time__day = archived_users_join_to_time_spine_by_day.metric_time__day
SETTINGS join_use_nulls = 1
