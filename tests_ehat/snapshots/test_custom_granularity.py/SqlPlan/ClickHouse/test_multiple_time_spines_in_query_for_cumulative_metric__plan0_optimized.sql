test_name: test_multiple_time_spines_in_query_for_cumulative_metric
test_filename: test_custom_granularity.py
sql_engine: ClickHouse
---
SELECT
  mf_time_spine.alien_day AS metric_time__alien_day
  , mf_time_spine_hour.ts AS metric_time__hour
  , SUM(simple_subdaily_metric_default_day_by_hour_and_more.__simple_subdaily_metric_default_day) AS subdaily_cumulative_window_metric
FROM ***************************.mf_time_spine_hour
INNER JOIN (
  SELECT
    toStartOfHour(archived_at) AS metric_time__hour
    , toStartOfDay(archived_at) AS metric_time__day
    , SUM(1) AS __simple_subdaily_metric_default_day
  FROM ***************************.dim_users
  GROUP BY
    toStartOfHour(archived_at)
    , toStartOfDay(archived_at)
) simple_subdaily_metric_default_day_by_hour_and_more
ON
  (
    simple_subdaily_metric_default_day_by_hour_and_more.metric_time__hour <= mf_time_spine_hour.ts
  ) AND (
    simple_subdaily_metric_default_day_by_hour_and_more.metric_time__hour > addHours(mf_time_spine_hour.ts, -3)
  )
LEFT OUTER JOIN
  ***************************.mf_time_spine
ON
  toStartOfDay(mf_time_spine_hour.ts) = mf_time_spine.ds
GROUP BY
  mf_time_spine.alien_day
  , mf_time_spine_hour.ts
SETTINGS join_use_nulls = 1
