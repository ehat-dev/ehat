test_name: test_min_max_metric_time
test_filename: test_query_rendering.py
docstring:
  Tests a plan to get the min & max distinct values of metric_time.
sql_engine: ClickHouse
---
SELECT
  CASE WHEN COUNT(*) > 0 THEN MIN(metric_time__day) END AS metric_time__day__min
  , CASE WHEN COUNT(*) > 0 THEN MAX(metric_time__day) END AS metric_time__day__max
FROM (
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
  GROUP BY ds
) distinct_day
SETTINGS join_use_nulls = 1
