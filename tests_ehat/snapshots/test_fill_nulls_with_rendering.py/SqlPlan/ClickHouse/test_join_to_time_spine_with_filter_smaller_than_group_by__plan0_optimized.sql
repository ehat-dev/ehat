test_name: test_join_to_time_spine_with_filter_smaller_than_group_by
test_filename: test_fill_nulls_with_rendering.py
sql_engine: ClickHouse
---
SELECT
  subq_23.metric_time__day AS metric_time__day
  , subq_18.__archived_users_join_to_time_spine AS archived_users_join_to_time_spine
FROM (
  SELECT
    toStartOfDay(ts) AS metric_time__day
  FROM ***************************.mf_time_spine_hour time_spine_src_28005
  WHERE (ts > '2020-01-01 00:09:00') AND (toStartOfDay(ts) = '2020-01-01')
  GROUP BY
    toStartOfDay(ts)
) subq_23
LEFT OUTER JOIN (
  SELECT
    toStartOfDay(archived_at) AS metric_time__day
    , SUM(1) AS __archived_users_join_to_time_spine
  FROM ***************************.dim_users users_ds_source_src_28000
  WHERE (
    toStartOfHour(archived_at) > '2020-01-01 00:09:00'
  ) AND (
    toStartOfDay(archived_at) = '2020-01-01'
  )
  GROUP BY
    toStartOfDay(archived_at)
) subq_18
ON
  subq_23.metric_time__day = subq_18.metric_time__day
SETTINGS join_use_nulls = 1
