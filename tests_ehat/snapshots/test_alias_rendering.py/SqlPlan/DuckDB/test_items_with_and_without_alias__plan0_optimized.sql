test_name: test_items_with_and_without_alias
test_filename: test_alias_rendering.py
docstring:
  Tests querying the same query item with and without an alias.
sql_engine: DuckDB
---
SELECT
  booking__is_instant AS aliased_is_instant
  , booking__is_instant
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
ORDER BY bookings, aliased_is_instant
