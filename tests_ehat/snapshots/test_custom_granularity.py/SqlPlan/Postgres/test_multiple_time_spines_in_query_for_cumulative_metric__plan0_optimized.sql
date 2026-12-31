test_name: test_multiple_time_spines_in_query_for_cumulative_metric
test_filename: test_custom_granularity.py
sql_engine: Postgres
---
WITH dim_users_rows AS (
  -- Read Elements From Semantic Model 'users_ds_source'
  -- Metric Time Dimension 'archived_at'
  SELECT
    DATE_TRUNC('hour', archived_at) AS metric_time__hour
    , DATE_TRUNC('day', archived_at) AS metric_time__day
    , 1 AS __simple_subdaily_metric_default_day
  FROM ***************************.dim_users
)

, simple_subdaily_metric_default_day_by_hour_and_more AS (
  SELECT
    metric_time__hour
    , metric_time__day
    , SUM(__simple_subdaily_metric_default_day) AS __simple_subdaily_metric_default_day
  FROM dim_users_rows
  GROUP BY
    metric_time__hour
    , metric_time__day
)

SELECT
  mf_time_spine.alien_day AS metric_time__alien_day
  , mf_time_spine_hour.ts AS metric_time__hour
  , SUM(simple_subdaily_metric_default_day_by_hour_and_more.__simple_subdaily_metric_default_day) AS subdaily_cumulative_window_metric
FROM ***************************.mf_time_spine_hour
INNER JOIN
  simple_subdaily_metric_default_day_by_hour_and_more
ON
  (
    simple_subdaily_metric_default_day_by_hour_and_more.metric_time__hour <= mf_time_spine_hour.ts
  ) AND (
    simple_subdaily_metric_default_day_by_hour_and_more.metric_time__hour > mf_time_spine_hour.ts - MAKE_INTERVAL(hours => 3)
  )
LEFT OUTER JOIN
  ***************************.mf_time_spine
ON
  DATE_TRUNC('day', mf_time_spine_hour.ts) = mf_time_spine.ds
GROUP BY
  mf_time_spine.alien_day
  , mf_time_spine_hour.ts
