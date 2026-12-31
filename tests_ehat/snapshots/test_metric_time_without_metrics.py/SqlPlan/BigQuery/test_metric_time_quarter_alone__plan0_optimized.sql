test_name: test_metric_time_quarter_alone
test_filename: test_metric_time_without_metrics.py
sql_engine: BigQuery
---
-- Read From Time Spine 'mf_time_spine'
-- Metric Time Dimension 'ds'
SELECT
  TIMESTAMP_TRUNC(ds, quarter) AS metric_time__quarter
FROM ***************************.mf_time_spine
GROUP BY
  metric_time__quarter
