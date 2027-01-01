test_name: test_no_metric_custom_granularity_metric_time
test_filename: test_custom_granularity.py
sql_engine: Databricks
---
-- Metric Time Dimension 'ds'
-- Join to Custom Granularity Dataset
SELECT
  mf_time_spine_2.alien_day AS metric_time__alien_day
FROM ***************************.mf_time_spine
LEFT OUTER JOIN
  ***************************.mf_time_spine mf_time_spine_2
ON
  mf_time_spine.ds = mf_time_spine_2.ds
GROUP BY
  mf_time_spine_2.alien_day
