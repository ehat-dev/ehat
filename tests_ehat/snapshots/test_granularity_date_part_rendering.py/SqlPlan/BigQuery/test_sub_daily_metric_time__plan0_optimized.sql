test_name: test_sub_daily_metric_time
test_filename: test_granularity_date_part_rendering.py
sql_engine: BigQuery
---
-- Read From Time Spine 'mf_time_spine_millisecond'
-- Metric Time Dimension 'ts'
SELECT
  ts AS metric_time__millisecond
FROM ***************************.mf_time_spine_millisecond
GROUP BY
  metric_time__millisecond
