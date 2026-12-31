test_name: test_join_to_time_spine_with_filter_smaller_than_group_by
test_filename: test_fill_nulls_with_rendering.py
sql_engine: ClickHouse
---
WITH mf_time_spine_hour_rows AS (
  SELECT
    ts AS metric_time__hour
    , toStartOfDay(ts) AS metric_time__day
  FROM ***************************.mf_time_spine_hour
)

, filtered_mf_time_spine_hour AS (
  SELECT
    metric_time__day
  FROM mf_time_spine_hour_rows
  WHERE (
    metric_time__hour > '2020-01-01 00:09:00'
  ) AND (
    metric_time__day = '2020-01-01'
  )
)

, distinct_day AS (
  SELECT
    metric_time__day
  FROM filtered_mf_time_spine_hour
  GROUP BY
    metric_time__day
)

, dim_users_rows AS (
  SELECT
    toStartOfHour(archived_at) AS metric_time__hour
    , toStartOfDay(archived_at) AS metric_time__day
    , 1 AS archived_users_join_to_time_spine
  FROM ***************************.dim_users
)

, filtered_dim_users AS (
  SELECT
    archived_users_join_to_time_spine AS __archived_users_join_to_time_spine
    , metric_time__day
  FROM dim_users_rows
  WHERE (
    metric_time__hour > '2020-01-01 00:09:00'
  ) AND (
    metric_time__day = '2020-01-01'
  )
)

, archived_users_join_to_time_spine_by_day AS (
  SELECT
    metric_time__day
    , SUM(__archived_users_join_to_time_spine) AS __archived_users_join_to_time_spine
  FROM filtered_dim_users
  GROUP BY
    metric_time__day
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
