test_name: test_join_to_time_spine_with_filter_smaller_than_group_by
test_filename: test_fill_nulls_with_rendering.py
sql_engine: BigQuery
---
WITH mf_time_spine_hour_rows AS (
  -- Read From Time Spine 'mf_time_spine_hour'
  SELECT
    ts AS metric_time__hour
    , TIMESTAMP_TRUNC(ts, day) AS metric_time__day
  FROM ***************************.mf_time_spine_hour
)

, distinct_day AS (
  SELECT
    metric_time__day
  FROM mf_time_spine_hour_rows
  WHERE (
    metric_time__hour > '2020-01-01 00:09:00'
  ) AND (
    metric_time__day = '2020-01-01'
  )
  GROUP BY
    metric_time__day
)

, dim_users_rows AS (
  -- Read Elements From Semantic Model 'users_ds_source'
  -- Metric Time Dimension 'archived_at'
  SELECT
    TIMESTAMP_TRUNC(archived_at, hour) AS metric_time__hour
    , TIMESTAMP_TRUNC(archived_at, day) AS metric_time__day
    , 1 AS archived_users_join_to_time_spine
  FROM ***************************.dim_users
)

, archived_users_join_to_time_spine_by_day AS (
  SELECT
    metric_time__day
    , SUM(archived_users_join_to_time_spine) AS __archived_users_join_to_time_spine
  FROM dim_users_rows
  WHERE (
    metric_time__hour > '2020-01-01 00:09:00'
  ) AND (
    metric_time__day = '2020-01-01'
  )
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
