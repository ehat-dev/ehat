test_name: test_skipped_pushdown
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests rendering a query where we expect to skip predicate pushdown because it is unsafe.

  This is the query rendering test for the scenarios where the push down evaluation indicates that we should
  skip pushdown, typically due to a lack of certainty over whether or not the query will return the same results.

  The specific scenario is less important here than that it match one that should not be pushed down.
sql_engine: Databricks
---
SELECT
  dim_listings_latest.country AS listing__country_latest
  , SUM(fct_bookings_rows.__bookings) AS bookings
FROM (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    listing_id AS listing
    , is_instant AS booking__is_instant
    , 1 AS __bookings
  FROM ***************************.fct_bookings
) fct_bookings_rows
LEFT OUTER JOIN
  ***************************.dim_listings_latest
ON
  fct_bookings_rows.listing = dim_listings_latest.listing_id
WHERE fct_bookings_rows.booking__is_instant OR dim_listings_latest.is_lux
GROUP BY
  dim_listings_latest.country
