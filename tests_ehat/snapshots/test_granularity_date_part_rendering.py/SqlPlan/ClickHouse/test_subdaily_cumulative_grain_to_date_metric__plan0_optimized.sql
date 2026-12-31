test_name: test_subdaily_cumulative_grain_to_date_metric
test_filename: test_granularity_date_part_rendering.py
sql_engine: ClickHouse
---
SELECT
  subq_15.ts AS metric_time__hour
  , SUM(subq_13.__simple_subdaily_metric_default_day) AS subdaily_cumulative_grain_to_date_metric
FROM ***************************.mf_time_spine_hour subq_15
INNER JOIN (
  SELECT
    metric_time__hour
    , SUM(__simple_subdaily_metric_default_day) AS __simple_subdaily_metric_default_day
  FROM (
    SELECT
      toStartOfHour(archived_at) AS metric_time__hour
      , 1 AS __simple_subdaily_metric_default_day
    FROM ***************************.dim_users users_ds_source_src_28000
  ) subq_12
  GROUP BY
    metric_time__hour
) subq_13
ON
  (
    subq_13.metric_time__hour <= subq_15.ts
  ) AND (
    subq_13.metric_time__hour >= toStartOfHour(subq_15.ts)
  )
GROUP BY
  subq_15.ts
SETTINGS join_use_nulls = 1
