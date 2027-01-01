test_name: test_derived_metric
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
SELECT
  metric_time__day
  , (bookings - ref_bookings) * 1.0 / bookings AS non_referred_bookings_pct
FROM (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , COUNT(referrer_id) AS ref_bookings
    , SUM(1) AS bookings
  FROM ***************************.fct_bookings bookings_source_src_28000
  GROUP BY
    toStartOfDay(ds)
) subq_18
SETTINGS join_use_nulls = 1
