test_name: test_subdaily_offset_window_metric
test_filename: test_granularity_date_part_rendering.py
sql_engine: BigQuery
---
WITH dim_users_rows AS (
  -- Read Elements From Semantic Model 'users_ds_source'
  -- Metric Time Dimension 'archived_at'
  SELECT
    TIMESTAMP_TRUNC(archived_at, hour) AS metric_time__hour
    , 1 AS __archived_users
  FROM ***************************.dim_users
)

, archived_users_by_hour AS (
  SELECT
    metric_time__hour
    , SUM(__archived_users) AS __archived_users
  FROM dim_users_rows
  GROUP BY
    metric_time__hour
)

, archived_users_by_hour_2 AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine_hour.ts AS metric_time__hour
    , archived_users_by_hour.__archived_users AS archived_users
  FROM ***************************.mf_time_spine_hour
  INNER JOIN
    archived_users_by_hour
  ON
    DATE_SUB(CAST(mf_time_spine_hour.ts AS DATETIME), INTERVAL 1 hour) = archived_users_by_hour.metric_time__hour
)

SELECT
  metric_time__hour
  , archived_users AS subdaily_offset_window_metric
FROM archived_users_by_hour_2
