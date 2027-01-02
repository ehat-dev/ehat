test_name: test_min_max_metric_time_week
test_filename: test_query_rendering.py
docstring:
  Tests a plan to get the min & max distinct values of metric_time with non-default granularity.
sql_engine: ClickHouse
---
SELECT
  CASE WHEN COUNT(*) > 0 THEN MIN(metric_time__week) END AS metric_time__week__min
  , CASE WHEN COUNT(*) > 0 THEN MAX(metric_time__week) END AS metric_time__week__max
FROM (
  SELECT
    toStartOfWeek(ds, 1) AS metric_time__week
  FROM ***************************.mf_time_spine
  GROUP BY toStartOfWeek(ds, 1)
) distinct_week
SETTINGS join_use_nulls = 1
