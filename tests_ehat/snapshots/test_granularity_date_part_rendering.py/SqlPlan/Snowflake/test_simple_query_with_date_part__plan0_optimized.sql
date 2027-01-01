test_name: test_simple_query_with_date_part
test_filename: test_granularity_date_part_rendering.py
sql_engine: Snowflake
---
-- Read Elements From Semantic Model 'bookings_source'
-- Metric Time Dimension 'ds'
SELECT
  EXTRACT(dayofweekiso FROM ds) AS metric_time__extract_dow
  , SUM(1) AS bookings
FROM ***************************.fct_bookings
GROUP BY
  EXTRACT(dayofweekiso FROM ds)
