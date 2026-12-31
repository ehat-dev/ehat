test_name: test_aliased_item_with_non_aliased_order_by
test_filename: test_alias_rendering.py
docstring:
  Tests querying an item with an alias, but not specifying the alias in the order-by.
sql_engine: DuckDB
---
SELECT
  booking__is_instant AS aliased_is_instant
  , SUM(__bookings) AS bookings
FROM (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    is_instant AS booking__is_instant
    , 1 AS __bookings
  FROM ***************************.fct_bookings
) fct_bookings_rows
GROUP BY
  booking__is_instant
ORDER BY aliased_is_instant
