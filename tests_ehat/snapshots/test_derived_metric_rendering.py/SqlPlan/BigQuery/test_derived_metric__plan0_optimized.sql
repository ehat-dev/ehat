test_name: test_derived_metric
test_filename: test_derived_metric_rendering.py
sql_engine: BigQuery
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , 1 AS __bookings
    , CASE WHEN referrer_id IS NOT NULL THEN 1 ELSE 0 END AS __referred_bookings
  FROM ***************************.fct_bookings
)

, fct_bookings_by_day AS (
  SELECT
    metric_time__day
    , SUM(__referred_bookings) AS ref_bookings
    , SUM(__bookings) AS bookings
  FROM fct_bookings_rows
  GROUP BY
    metric_time__day
)

SELECT
  metric_time__day
  , (bookings - ref_bookings) * 1.0 / bookings AS non_referred_bookings_pct
FROM fct_bookings_by_day
