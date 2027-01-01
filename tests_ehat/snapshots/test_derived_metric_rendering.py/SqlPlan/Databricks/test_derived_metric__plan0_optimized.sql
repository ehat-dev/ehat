test_name: test_derived_metric
test_filename: test_derived_metric_rendering.py
sql_engine: Databricks
---
SELECT
  metric_time__day
  , (bookings - ref_bookings) * 1.0 / bookings AS non_referred_bookings_pct
FROM (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , COUNT(referrer_id) AS ref_bookings
    , SUM(1) AS bookings
  FROM ***************************.fct_bookings
  GROUP BY
    DATE_TRUNC('day', ds)
) fct_bookings_by_day
