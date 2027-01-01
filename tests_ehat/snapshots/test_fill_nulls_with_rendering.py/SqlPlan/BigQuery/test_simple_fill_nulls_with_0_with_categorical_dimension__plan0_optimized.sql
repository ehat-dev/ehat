test_name: test_simple_fill_nulls_with_0_with_categorical_dimension
test_filename: test_fill_nulls_with_rendering.py
sql_engine: BigQuery
---
-- Read Elements From Semantic Model 'bookings_source'
-- Metric Time Dimension 'ds'
SELECT
  is_instant AS booking__is_instant
  , COALESCE(SUM(1), 0) AS bookings_fill_nulls_with_0
FROM ***************************.fct_bookings
GROUP BY
  booking__is_instant
