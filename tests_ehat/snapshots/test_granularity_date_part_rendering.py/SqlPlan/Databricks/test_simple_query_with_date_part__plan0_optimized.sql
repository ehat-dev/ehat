test_name: test_simple_query_with_date_part
test_filename: test_granularity_date_part_rendering.py
sql_engine: Databricks
---
SELECT
  metric_time__extract_dow
  , SUM(__bookings) AS bookings
FROM (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    EXTRACT(DAYOFWEEK_ISO FROM ds) AS metric_time__extract_dow
    , 1 AS __bookings
  FROM ***************************.fct_bookings
) fct_bookings_rows
GROUP BY
  metric_time__extract_dow
