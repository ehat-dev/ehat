test_name: test_metric_time_date_part
test_filename: test_granularity_date_part_rendering.py
sql_engine: BigQuery
---
-- Read From Time Spine 'mf_time_spine'
-- Metric Time Dimension 'ds'
SELECT
  EXTRACT(year FROM ds) AS metric_time__extract_year
FROM ***************************.mf_time_spine
GROUP BY
  metric_time__extract_year
