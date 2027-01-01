test_name: test_metric_time_only
test_filename: test_metric_time_without_metrics.py
docstring:
  Tests querying only metric time.
sql_engine: BigQuery
---
SELECT
  ds AS metric_time__day
FROM ***************************.mf_time_spine
GROUP BY
  metric_time__day
