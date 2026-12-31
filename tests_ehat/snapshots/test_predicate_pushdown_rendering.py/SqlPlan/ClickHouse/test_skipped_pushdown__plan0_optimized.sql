test_name: test_skipped_pushdown
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests rendering a query where we expect to skip predicate pushdown because it is unsafe.

  This is the query rendering test for the scenarios where the push down evaluation indicates that we should
  skip pushdown, typically due to a lack of certainty over whether or not the query will return the same results.

  The specific scenario is less important here than that it match one that should not be pushed down.
sql_engine: ClickHouse
---
WITH fct_bookings_rows AS (
  SELECT
    listing_id AS listing
    , is_instant AS booking__is_instant
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, fct_bookings_with_dim_listings_latest AS (
  SELECT
    fct_bookings_rows.booking__is_instant AS booking__is_instant
    , dim_listings_latest.country AS listing__country_latest
    , dim_listings_latest.is_lux AS listing__is_lux_latest
    , fct_bookings_rows.__bookings AS bookings
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    ***************************.dim_listings_latest
  ON
    fct_bookings_rows.listing = dim_listings_latest.listing_id
)

, filtered_fct_bookings AS (
  SELECT
    bookings AS __bookings
    , listing__country_latest
  FROM fct_bookings_with_dim_listings_latest
  WHERE booking__is_instant OR listing__is_lux_latest
)

SELECT
  listing__country_latest
  , SUM(__bookings) AS bookings
FROM filtered_fct_bookings
GROUP BY
  listing__country_latest
SETTINGS join_use_nulls = 1
