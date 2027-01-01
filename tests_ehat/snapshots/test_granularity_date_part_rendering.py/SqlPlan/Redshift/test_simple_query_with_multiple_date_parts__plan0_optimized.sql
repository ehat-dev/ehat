test_name: test_simple_query_with_multiple_date_parts
test_filename: test_granularity_date_part_rendering.py
sql_engine: Redshift
---
-- Read Elements From Semantic Model 'bookings_source'
-- Metric Time Dimension 'ds'
-- Select: [
--   '__bookings',
--   'metric_time__extract_day',
--   'metric_time__extract_dow',
--   'metric_time__extract_doy',
--   'metric_time__extract_month',
--   'metric_time__extract_quarter',
--   'metric_time__extract_year',
-- ]
-- Select: [
--   '__bookings',
--   'metric_time__extract_day',
--   'metric_time__extract_dow',
--   'metric_time__extract_doy',
--   'metric_time__extract_month',
--   'metric_time__extract_quarter',
--   'metric_time__extract_year',
-- ]
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  EXTRACT(year FROM ds) AS metric_time__extract_year
  , EXTRACT(quarter FROM ds) AS metric_time__extract_quarter
  , EXTRACT(month FROM ds) AS metric_time__extract_month
  , EXTRACT(day FROM ds) AS metric_time__extract_day
  , CASE WHEN EXTRACT(dow FROM ds) = 0 THEN EXTRACT(dow FROM ds) + 7 ELSE EXTRACT(dow FROM ds) END AS metric_time__extract_dow
  , EXTRACT(doy FROM ds) AS metric_time__extract_doy
  , SUM(1) AS bookings
FROM ***************************.fct_bookings bookings_source_src_28000
GROUP BY
  EXTRACT(year FROM ds)
  , EXTRACT(quarter FROM ds)
  , EXTRACT(month FROM ds)
  , EXTRACT(day FROM ds)
  , CASE WHEN EXTRACT(dow FROM ds) = 0 THEN EXTRACT(dow FROM ds) + 7 ELSE EXTRACT(dow FROM ds) END
  , EXTRACT(doy FROM ds)
