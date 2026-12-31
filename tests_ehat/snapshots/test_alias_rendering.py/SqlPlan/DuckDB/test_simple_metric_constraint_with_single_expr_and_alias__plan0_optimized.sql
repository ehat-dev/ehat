test_name: test_simple_metric_constraint_with_single_expr_and_alias
test_filename: test_alias_rendering.py
sql_engine: DuckDB
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , is_instant AS booking__is_instant
    , 1 AS bookings
  FROM ***************************.fct_bookings
)

, delayed_bookings_by_day AS (
  SELECT
    metric_time__day
    , SUM(bookings) AS delayed_bookings
  FROM fct_bookings_rows
  WHERE NOT booking__is_instant
  GROUP BY
    metric_time__day
)

SELECT
  metric_time__day
  , delayed_bookings * 2 AS double_counted_delayed_bookings
FROM delayed_bookings_by_day
