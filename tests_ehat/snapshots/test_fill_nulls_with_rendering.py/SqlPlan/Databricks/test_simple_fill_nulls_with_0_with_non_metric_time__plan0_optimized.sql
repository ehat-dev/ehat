test_name: test_simple_fill_nulls_with_0_with_non_metric_time
test_filename: test_fill_nulls_with_rendering.py
sql_engine: Databricks
---
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  booking__paid_at__day
  , COALESCE(__bookings_fill_nulls_with_0, 0) AS bookings_fill_nulls_with_0
FROM (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  -- Select: ['__bookings_fill_nulls_with_0', 'booking__paid_at__day']
  -- Select: ['__bookings_fill_nulls_with_0', 'booking__paid_at__day']
  -- Aggregate Inputs for Simple Metrics
  SELECT
    DATE_TRUNC('day', paid_at) AS booking__paid_at__day
    , SUM(1) AS __bookings_fill_nulls_with_0
  FROM ***************************.fct_bookings bookings_source_src_28000
  GROUP BY
    DATE_TRUNC('day', paid_at)
) subq_10
