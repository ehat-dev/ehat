test_name: test_simple_metric_constraint_with_reused_simple_metric
test_filename: test_query_rendering.py
sql_engine: Redshift
---
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  metric_time__day
  , CAST(booking_value_with_is_instant_constraint AS DOUBLE PRECISION) / CAST(NULLIF(booking_value, 0) AS DOUBLE PRECISION) AS instant_booking_value_ratio
FROM (
  -- Compute Conditional Simple Metrics
  SELECT
    metric_time__day
    , SUM(CASE
      WHEN booking__is_instant
        THEN __booking_value
    END) AS booking_value_with_is_instant_constraint
    , SUM(__booking_value) AS booking_value
  FROM (
    -- Read Elements From Semantic Model 'bookings_source'
    -- Metric Time Dimension 'ds'
    -- Select: ['__booking_value', 'booking__is_instant', 'metric_time__day']
    SELECT
      DATE_TRUNC('day', ds) AS metric_time__day
      , is_instant AS booking__is_instant
      , booking_value AS __booking_value
    FROM ***************************.fct_bookings bookings_source_src_28000
  ) subq_17
  GROUP BY
    metric_time__day
) subq_18
