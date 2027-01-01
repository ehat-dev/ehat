test_name: test_simple_metric_constraint_with_single_expr_and_alias
test_filename: test_alias_rendering.py
sql_engine: DuckDB
---
SELECT
  metric_time__day
  , delayed_bookings * 2 AS double_counted_delayed_bookings
FROM (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , SUM(1) AS delayed_bookings
  FROM ***************************.fct_bookings
  WHERE NOT is_instant
  GROUP BY
    DATE_TRUNC('day', ds)
) delayed_bookings_by_day
