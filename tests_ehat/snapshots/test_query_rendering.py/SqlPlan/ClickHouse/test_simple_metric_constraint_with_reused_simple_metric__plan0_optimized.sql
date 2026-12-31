test_name: test_simple_metric_constraint_with_reused_simple_metric
test_filename: test_query_rendering.py
sql_engine: ClickHouse
---
SELECT
  metric_time__day
  , CAST(booking_value_with_is_instant_constraint AS Nullable(Float64)) / CAST(NULLIF(booking_value, 0) AS Nullable(Float64)) AS instant_booking_value_ratio
FROM (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , SUM(CASE
      WHEN bookings_source_src_28000.is_instant
        THEN bookings_source_src_28000.booking_value
    END) AS booking_value_with_is_instant_constraint
    , SUM(booking_value) AS booking_value
  FROM ***************************.fct_bookings bookings_source_src_28000
  GROUP BY
    toStartOfDay(ds)
) subq_18
SETTINGS join_use_nulls = 1
