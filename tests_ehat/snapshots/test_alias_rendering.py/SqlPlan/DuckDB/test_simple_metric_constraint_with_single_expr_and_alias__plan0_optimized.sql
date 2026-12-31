test_name: test_simple_metric_constraint_with_single_expr_and_alias
test_filename: test_alias_rendering.py
sql_engine: DuckDB
---
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  metric_time__day
  , delayed_bookings * 2 AS double_counted_delayed_bookings
FROM (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  -- Select: ['__bookings', 'booking__is_instant', 'metric_time__day']
  -- Constrain Output with WHERE
  -- Select: ['__bookings', 'metric_time__day']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , SUM(1) AS delayed_bookings
  FROM ***************************.fct_bookings bookings_source_src_28000
  WHERE NOT is_instant
  GROUP BY
    DATE_TRUNC('day', ds)
) subq_14
