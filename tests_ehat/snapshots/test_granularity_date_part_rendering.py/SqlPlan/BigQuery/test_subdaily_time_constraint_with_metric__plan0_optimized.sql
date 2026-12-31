test_name: test_subdaily_time_constraint_with_metric
test_filename: test_granularity_date_part_rendering.py
sql_engine: BigQuery
---
WITH filtered_mf_time_spine_hour AS (
  -- Read From Time Spine 'mf_time_spine_hour'
  SELECT
    ts AS metric_time__hour
  FROM ***************************.mf_time_spine_hour
  WHERE ts BETWEEN '2020-01-01 02:00:00' AND '2020-01-01 05:00:00'
)

, filtered_dim_users AS (
  -- Read Elements From Semantic Model 'users_ds_source'
  -- Metric Time Dimension 'archived_at'
  SELECT
    TIMESTAMP_TRUNC(archived_at, hour) AS metric_time__hour
    , 1 AS __subdaily_join_to_time_spine_metric
  FROM ***************************.dim_users
  WHERE TIMESTAMP_TRUNC(archived_at, hour) BETWEEN '2020-01-01 02:00:00' AND '2020-01-01 05:00:00'
)

, subdaily_join_to_time_spine_metric_by_hour AS (
  SELECT
    metric_time__hour
    , SUM(__subdaily_join_to_time_spine_metric) AS __subdaily_join_to_time_spine_metric
  FROM filtered_dim_users
  GROUP BY
    metric_time__hour
)

SELECT
  filtered_mf_time_spine_hour.metric_time__hour AS metric_time__hour
  , subdaily_join_to_time_spine_metric_by_hour.__subdaily_join_to_time_spine_metric AS subdaily_join_to_time_spine_metric
FROM filtered_mf_time_spine_hour
LEFT OUTER JOIN
  subdaily_join_to_time_spine_metric_by_hour
ON
  filtered_mf_time_spine_hour.metric_time__hour = subdaily_join_to_time_spine_metric_by_hour.metric_time__hour
WHERE filtered_mf_time_spine_hour.metric_time__hour BETWEEN '2020-01-01 02:00:00' AND '2020-01-01 05:00:00'
