test_name: test_simple_query_with_multiple_date_parts
test_filename: test_granularity_date_part_rendering.py
sql_engine: Databricks
---
-- Read Elements From Semantic Model 'bookings_source'
-- Metric Time Dimension 'ds'
SELECT
  EXTRACT(year FROM ds) AS metric_time__extract_year
  , EXTRACT(quarter FROM ds) AS metric_time__extract_quarter
  , EXTRACT(month FROM ds) AS metric_time__extract_month
  , EXTRACT(day FROM ds) AS metric_time__extract_day
  , EXTRACT(DAYOFWEEK_ISO FROM ds) AS metric_time__extract_dow
  , EXTRACT(doy FROM ds) AS metric_time__extract_doy
  , SUM(1) AS bookings
FROM ***************************.fct_bookings
GROUP BY
  EXTRACT(year FROM ds)
  , EXTRACT(quarter FROM ds)
  , EXTRACT(month FROM ds)
  , EXTRACT(day FROM ds)
  , EXTRACT(DAYOFWEEK_ISO FROM ds)
  , EXTRACT(doy FROM ds)
