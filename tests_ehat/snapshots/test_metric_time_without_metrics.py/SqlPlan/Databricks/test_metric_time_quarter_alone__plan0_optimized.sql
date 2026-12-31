test_name: test_metric_time_quarter_alone
test_filename: test_metric_time_without_metrics.py
sql_engine: Databricks
---
-- Read From Time Spine 'mf_time_spine'
-- Metric Time Dimension 'ds'
SELECT
  DATE_TRUNC('quarter', ds) AS metric_time__quarter
FROM ***************************.mf_time_spine
GROUP BY
  DATE_TRUNC('quarter', ds)
