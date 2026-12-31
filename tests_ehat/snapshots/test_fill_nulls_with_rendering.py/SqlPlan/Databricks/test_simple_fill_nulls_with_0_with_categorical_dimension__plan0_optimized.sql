test_name: test_simple_fill_nulls_with_0_with_categorical_dimension
test_filename: test_fill_nulls_with_rendering.py
sql_engine: Databricks
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    is_instant AS booking__is_instant
    , 1 AS __bookings_fill_nulls_with_0
  FROM ***************************.fct_bookings
)

, bookings_fill_nulls_with_0_by_is_instant AS (
  SELECT
    booking__is_instant
    , SUM(__bookings_fill_nulls_with_0) AS __bookings_fill_nulls_with_0
  FROM fct_bookings_rows
  GROUP BY
    booking__is_instant
)

SELECT
  booking__is_instant
  , COALESCE(__bookings_fill_nulls_with_0, 0) AS bookings_fill_nulls_with_0
FROM bookings_fill_nulls_with_0_by_is_instant
