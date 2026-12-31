test_name: test_subdaily_granularity_overrides_metric_default_granularity
test_filename: test_granularity_date_part_rendering.py
sql_engine: BigQuery
---
WITH dim_users_rows AS (
  -- Read Elements From Semantic Model 'users_ds_source'
  -- Metric Time Dimension 'archived_at'
  SELECT
    TIMESTAMP_TRUNC(archived_at, hour) AS metric_time__hour
    , 1 AS __subdaily_join_to_time_spine_metric
  FROM ***************************.dim_users
)

, subdaily_join_to_time_spine_metric_by_hour AS (
  SELECT
    metric_time__hour
    , SUM(__subdaily_join_to_time_spine_metric) AS __subdaily_join_to_time_spine_metric
  FROM dim_users_rows
  GROUP BY
    metric_time__hour
)

SELECT
  mf_time_spine_hour.ts AS metric_time__hour
  , subdaily_join_to_time_spine_metric_by_hour.__subdaily_join_to_time_spine_metric AS subdaily_join_to_time_spine_metric
FROM ***************************.mf_time_spine_hour
LEFT OUTER JOIN
  subdaily_join_to_time_spine_metric_by_hour
ON
  mf_time_spine_hour.ts = subdaily_join_to_time_spine_metric_by_hour.metric_time__hour
