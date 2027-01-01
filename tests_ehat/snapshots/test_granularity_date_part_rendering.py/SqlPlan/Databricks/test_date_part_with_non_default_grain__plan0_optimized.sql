test_name: test_date_part_with_non_default_grain
test_filename: test_granularity_date_part_rendering.py
sql_engine: Databricks
---
-- Read Elements From Semantic Model 'users_ds_source'
-- Metric Time Dimension 'archived_at'
SELECT
  EXTRACT(year FROM archived_at) AS metric_time__extract_year
  , SUM(1) AS archived_users
FROM ***************************.dim_users
WHERE EXTRACT(day FROM archived_at) = '2020-01-01'
GROUP BY
  EXTRACT(year FROM archived_at)
