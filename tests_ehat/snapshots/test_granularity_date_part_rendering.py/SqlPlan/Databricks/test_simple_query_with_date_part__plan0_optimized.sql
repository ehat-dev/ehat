test_name: test_simple_query_with_date_part
test_filename: test_granularity_date_part_rendering.py
sql_engine: Databricks
---
-- Read Elements From Semantic Model 'bookings_source'
-- Metric Time Dimension 'ds'
SELECT
  EXTRACT(DAYOFWEEK_ISO FROM ds) AS metric_time__extract_dow
  , SUM(1) AS bookings
FROM ***************************.fct_bookings
GROUP BY
  EXTRACT(DAYOFWEEK_ISO FROM ds)
